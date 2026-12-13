"""提供论文评审的初审意见发布。"""

from datetime import datetime, timedelta

from psycopg2.extensions import connection as DatabaseConnection

from app.core.database import Database
from app.modules.notifications.mail_service import NotificationService
from app.modules.reviews.deadline_rules import MIN_REPLY_TIME
from app.modules.reviews.discussion_repository import DiscussionRepository
from app.modules.reviews.discussion_schemas import DiscussionPaper


class ReviewPublicationRepository:
    """访问论文评审所需的数据库记录。"""
    def due_papers(self, connection: DatabaseConnection) -> list[int]:
        """找出已到回复开始时间、且仍存在未发布正式初审的有效论文编号列表。

        Args:
            connection: 调用方当前的数据库连接。

        Returns:
            符合业务查询条件的记录列表，无匹配时返回空列表。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                '''
                SELECT DISTINCT p.id
                FROM papers p
                JOIN conferences c ON c.id = p.conference_id
                JOIN review_tasks t ON t.paper_id = p.id
                JOIN initial_reviews r ON r.task_id = t.id
                WHERE c.rebuttal_starts_at <= clock_timestamp()
                  AND t.published_at IS NOT NULL
                  AND r.submitted_at IS NOT NULL
                  AND r.published_at IS NULL
                  AND p.deleted_at IS NULL
                  AND p.withdrawn_at IS NULL
                  AND p.exited_at IS NULL
                ORDER BY p.id
                '''
            )
            return [row[0] for row in cursor.fetchall()]

    def publish(self, connection: DatabaseConnection, task_id: int, now: datetime) -> None:
        """为指定任务的初审意见写入发布时间，保留原初审内容不变。

        Args:
            connection: 调用方当前的数据库连接。
            task_id: 目标审稿任务的编号。
            now: 判定业务窗口所使用的当前时间。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE initial_reviews
                SET published_at = GREATEST(%s, submitted_at),
                    updated_at = GREATEST(%s, updated_at + INTERVAL '1 microsecond')
                WHERE task_id = %s AND published_at IS NULL
                """,
                (now, now, task_id),
            )

    def message(
        self,
        connection: DatabaseConnection,
        paper: DiscussionPaper,
        user_id: int,
        event_key: str,
        title: str,
        content: str,
        kind: str,
    ) -> int | None:
        """为指定用户写入一条尚未记录的业务站内消息。

        Args:
            connection: 调用方当前的数据库连接。
            paper: 本次处理的论文及其业务状态。
            user_id: 目标用户账号的编号。
            event_key: 识别同一通知或邮件事件的唯一业务键。
            title: 页面列表中展示的标题。
            content: 用于存储或展示的当前内容。
            kind: reviewer 导入审稿人，guest 导入报告嘉宾。

        Returns:
            新建站内消息的编号。已有相同接收者和事件时返回 None。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                'SELECT 1 FROM notifications WHERE recipient_id = %s AND event_key = %s',
                (user_id, event_key),
            )
            if cursor.fetchone():
                return None  # 已经发过同类提醒，直接跳过防重

            cursor.execute(
                '''
                INSERT INTO notifications(conference_id, recipient_id, event_key, message_type, title, content, paper_id)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                ''',
                (paper.conference_id, user_id, event_key, kind, title, content, paper.id),
            )
            row = cursor.fetchone()
            assert row is not None
            return int(row[0])

    def remind_admins(self, connection: DatabaseConnection, paper: DiscussionPaper, task_id: int) -> None:
        """作者回复时间不足时通知本会议管理员调整期限。

        Args:
            connection: 调用方当前的数据库连接。
            paper: 本次处理的论文及其业务状态。
            task_id: 目标审稿任务的编号。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                'SELECT user_id FROM conference_admins WHERE conference_id = %s',
                (paper.conference_id,),
            )
            users = [row[0] for row in cursor.fetchall()]

        for user_id in users:
            self.message(
                connection,
                paper,
                user_id,
                f'review-release-blocked:{task_id}',  # 按任务编号幂等去重
                '初审发布待调整期限',
                f'论文 {paper.paper_number} 有初审尚未发布，剩余回复时间不足48小时，请调整该论文后续期限。',
                'admin_reminder',
            )


class ReviewPublicationService:
    """处理论文评审的业务操作。

    Attributes:
        database: 提供应用数据库连接和事务的对象。
        repository: 负责当前模块与数据库读写的业务仓储。
        discussions: 读写论文评审意见及回复的仓储。
        notifications: 记录站内通知并生成业务邮件任务的服务。
    """
    def __init__(
        self,
        database: Database,
        repository: ReviewPublicationRepository,
        discussions: DiscussionRepository,
        notifications: NotificationService,
    ) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            database: 提供应用数据库连接和事务的对象。
            repository: 负责当前模块与数据库读写的业务仓储。
            discussions: 读写论文评审意见及回复的仓储。
            notifications: 记录站内通知并生成业务邮件任务的服务。
        """
        self.database = database
        self.repository = repository
        self.discussions = discussions
        self.notifications = notifications

    def publish_paper(self, connection: DatabaseConnection, paper: DiscussionPaper, now: datetime) -> int:
        """向论文作者发布已提交的初审意见并发送通知。

        初审意见可以分批开放。剩余回复时间不足 48 小时时暂缓发布并提醒管理员。

        Args:
            connection: 调用方当前的数据库连接。
            paper: 本次处理的论文及其业务状态。
            now: 判定业务窗口所使用的当前时间。

        Returns:
            本次操作统计或处理的记录数量。
        """
        # 1. 论文已停止评审或尚未到 rebuttal 开始时间，直接返回 0
        if paper.stopped or now < paper.starts_at:
            return 0

        # 2. 遍历该论文全部已提交初审，逐份发布（不满足 48 小时回复窗口则暂缓并提醒管理员）
        published = 0
        for review in self.discussions.reviews(connection, paper.id, False):
            if review.published_at is not None:
                continue  # 已发布过的意见跳过

            if paper.due_at - now < MIN_REPLY_TIME:  # 保障作者至少拥有 48 小时回复时间
                self.repository.remind_admins(connection, paper, int(review.task_id))
                continue

            self.repository.publish(connection, int(review.task_id), now)
            published += 1

        # 3. 只要本轮有新意见发布，按论文幂等事件键通知投稿人并入队邮件
        if published:
            key = f'rebuttal-open:{paper.id}'
            content = (
                f'论文 {paper.paper_number} 的初审意见已开放，请在“我的论文”中查看并回复。'
                f'回复截止时间（UTC）：{paper.due_at.isoformat()}。'
            )
            message_id = self.repository.message(
                connection, paper, paper.submitter_id, key, '初审意见已开放', content, 'rebuttal_open',
            )
            if message_id is not None:  # 仅首次生成站内信时同步入队邮件，防止重复发信
                self.notifications.enqueue_notice(
                    connection,
                    key,
                    message_id,
                    paper.email,
                    '学术会议系统：初审意见已开放',
                    content,
                    min(paper.due_at, now + timedelta(days=7)),
                )

        return published

    def check_due(self) -> int:
        """后台定时扫描入口：逐篇独立事务补查到期初审发布。

        Returns:
            本次操作统计或处理的记录数量。
        """
        with self.database.transaction() as connection:
            papers = self.repository.due_papers(connection)

        count = 0
        for paper_id in papers:
            with self.database.transaction() as connection:
                paper = self.discussions.paper(connection, paper_id)  # 锁会议与论文
                if paper is not None:
                    count += self.publish_paper(connection, paper, self.database.now(connection))

        return count
