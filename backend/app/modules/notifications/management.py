import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel
from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor

from app.core.errors import BusinessError
from app.modules.notifications.repository import EmailTaskRepository
from app.modules.notifications.types import ClaimedEmail
from app.modules.schedule.service import ScheduleService

MailStatus = Literal['pending', 'sending', 'sent', 'failed', 'uncertain', 'cancelled']


class ManagedMail(BaseModel):
    """管理端展示的单条会议业务邮件任务摘要（不含加密正文）。"""

    id: str
    event_key: str
    subject: str
    recipient_email: str
    status: MailStatus
    attempt_count: int
    next_attempt_at: datetime | None
    last_error: str | None
    created_at: datetime
    sent_at: datetime | None
    payload_expires_at: datetime | None


class MailPage(BaseModel):
    """管理端邮件任务分页列表。"""

    items: list[ManagedMail]
    total: int
    page: int
    page_size: int


class MailManagementRepository:
    def list_tasks(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        page: int,
        page_size: int,
        status: MailStatus | None,
    ) -> MailPage:
        """分页列出关联本会议站内消息的业务邮件（不返回加密正文与系统级注册/重置邮件）。"""
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            # 1. 统计符合条件的邮件总数
            cursor.execute(
                '''
                SELECT count(*) AS total
                FROM email_tasks e
                JOIN notifications n ON n.id = e.notification_id
                WHERE n.conference_id = %s AND (%s OR e.status = %s)
                ''',
                (conference_id, status is None, status),
            )
            count = cursor.fetchone()
            assert count is not None

            # 2. 按任务编号倒序读取当前页记录
            cursor.execute(
                '''
                SELECT e.id::text, e.event_key, e.subject, e.recipient_email, e.status,
                       e.attempt_count, e.next_attempt_at, e.last_error, e.created_at,
                       e.sent_at, e.payload_expires_at
                FROM email_tasks e
                JOIN notifications n ON n.id = e.notification_id
                WHERE n.conference_id = %s AND (%s OR e.status = %s)
                ORDER BY e.id DESC
                LIMIT %s OFFSET %s
                ''',
                (conference_id, status is None, status, page_size, (page - 1) * page_size),
            )
            items = [ManagedMail.model_validate(row) for row in cursor.fetchall()]

            # 3. 脱敏错误文案：页面只展示固定提示，避免把底层 SMTP 地址或凭据暴露到前端
            for item in items:
                if item.last_error:
                    item.last_error = (
                        '投递结果待确认，重试可能重复送达'
                        if item.status == 'uncertain'
                        else '发送未完成或任务已失效，请检查邮件服务与业务状态'
                    )

            return MailPage(items=items, total=count['total'], page=page, page_size=page_size)

    def lock_task(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        task_id: int,
    ) -> tuple[ClaimedEmail, MailStatus, bool] | None:
        """行锁锁定本会议的指定邮件任务，并返回其状态及正文/租约是否可重试。"""
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                '''
                SELECT e.id, e.event_key, e.recipient_email, e.subject, e.payload_ciphertext,
                       e.payload_expires_at, e.attempt_count, e.locked_until, e.status,
                       clock_timestamp() AS now
                FROM email_tasks e
                JOIN notifications n ON n.id = e.notification_id
                WHERE n.conference_id = %s AND e.id = %s
                FOR UPDATE OF e
                ''',
                (conference_id, task_id),
            )
            row = cursor.fetchone()
            if row is None:
                return None

            task = ClaimedEmail(
                id=row['id'],
                event_key=row['event_key'],
                recipient_email=row['recipient_email'],
                subject=row['subject'],
                payload_ciphertext=bytes(row['payload_ciphertext']) if row['payload_ciphertext'] is not None else b'',
                payload_expires_at=row['payload_expires_at'] or row['now'],
                attempt_count=row['attempt_count'],
                locked_until=row['locked_until'] or row['now'],
            )
            # 只有密文仍在、未过期、且没有被发信进程持有租约时，才允许手动重试
            available = (
                bool(row['payload_ciphertext'])
                and task['payload_expires_at'] > row['now']
                and (row['locked_until'] is None or row['locked_until'] <= row['now'])
            )
            return task, row['status'], available

    def retry(self, connection: DatabaseConnection, task_id: int) -> None:
        """在原记录上重置状态为 pending，开启新一轮最多 5 次尝试（保留原 event_key 防重）。"""
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE email_tasks
                SET status = 'pending',
                    attempt_count = 0,
                    next_attempt_at = clock_timestamp(),
                    locked_until = NULL,
                    last_error = NULL
                WHERE id = %s
                """,
                (task_id,),
            )


class MailManagementService:
    def __init__(self, schedule: ScheduleService, repository: MailManagementRepository, mail: EmailTaskRepository) -> None:
        self.schedule = schedule
        self.database = schedule.database
        self.repository = repository
        self.mail = mail

    def list_tasks(
        self,
        conference_id: int,
        user_id: int,
        page: int,
        page_size: int,
        status: MailStatus | None,
    ) -> MailPage:
        """校验本会议管理权限后返回邮件任务分页列表。"""
        with self.database.transaction() as connection:
            self.schedule.lock_conference(connection, conference_id, user_id)
            return self.repository.list_tasks(connection, conference_id, page, page_size, status)

    def retry(self, conference_id: int, user_id: int, task_id: int) -> None:
        """管理员手动重试本会议的失败/不确定邮件（实际发送仍由独立 worker 进程异步完成）。"""
        with self.database.transaction() as connection:
            # 1. 先锁会议再锁邮件任务行，验证权限和任务归属
            self.schedule.lock_conference(connection, conference_id, user_id)
            result = self.repository.lock_task(connection, conference_id, task_id)
            if result is None:
                raise BusinessError('MAIL_NOT_FOUND', '邮件任务不存在', 404)

            # 2. 只有 failed / uncertain 且正文未过期的任务允许重试
            task, status, available = result
            if status not in {'failed', 'uncertain'} or not available:
                raise BusinessError('MAIL_NOT_RETRYABLE', '仅可重试未过期、未在发送且正文可用的失败邮件', 409)

            # 3. 核对邮件对应的原始业务是否仍然有效（如论文已撤稿则禁止重发）
            match = re.fullmatch(r'(task-open|rebuttal-open|decision-published|final-returned):(\d+)', task['event_key'])
            valid = False
            if match:
                event, business_id = match[1], int(match[2])
                if event == 'task-open':
                    valid = self.mail.is_open_task_current(connection, task, business_id, check_claim=False)
                elif event == 'rebuttal-open':
                    valid = self.mail.is_rebuttal_current(connection, task, business_id, check_claim=False)
                elif event == 'decision-published':
                    valid = self.mail.is_decision_current(connection, task, business_id, check_claim=False)
                elif event == 'final-returned':
                    valid = self.mail.is_final_return_current(connection, task, business_id, check_claim=False)

            if not valid:
                raise BusinessError('MAIL_EXPIRED', '对应业务已经失效，不能重试', 409)

            # 4. 重置任务为 pending，等待独立发信进程下一轮领取投递
            self.repository.retry(connection, task_id)
