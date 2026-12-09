"""提供站内消息与业务邮件的数据库查询及写入。"""

from datetime import datetime
import math
from typing import Literal, cast

from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor

from app.modules.notifications.mail_types import ClaimedEmail


class EmailTaskRepository:
    """访问站内消息与业务邮件所需的数据库记录。"""
    def resend_wait(self, connection: DatabaseConnection, user_id: int) -> int:
        """计算再次申请初始密码需要等待的秒数，0 表示可以申请。

        Args:
            connection: 调用方当前的数据库连接。
            user_id: 目标用户账号的编号。

        Returns:
            本次操作统计或处理的记录数量。
        """
        with connection.cursor() as cursor:
            # 统计近一小时内初始密码邮件的次数以及最早、最近生成时间
            cursor.execute(
                """
                SELECT count(*), min(created_at), max(created_at), clock_timestamp()
                FROM email_tasks
                WHERE event_key LIKE %s
                  AND created_at > clock_timestamp() - INTERVAL '1 hour'
                """,
                (f"initial-password:{user_id}:%",),
            )
            row = cursor.fetchone()
            assert row is not None
            count, first, last, now = row

            # 单次重发至少间隔 60 秒；一小时内满 5 次需等待最早一条滑出窗口
            wait = (
                max(0, math.ceil(60 - (now - last).total_seconds()))
                if last is not None
                else 0
            )
            if count >= 5:
                wait = max(wait, math.ceil(3600 - (now - first).total_seconds()))
            return wait

    def cancel_initial_password(
        self,
        connection: DatabaseConnection,
        user_id: int,
    ) -> None:
        """取消指定账号未完成投递的初始密码邮件。

        Args:
            connection: 调用方当前的数据库连接。
            user_id: 目标用户账号的编号。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE email_tasks
                SET status = 'cancelled',
                    payload_ciphertext = NULL,
                    locked_until = NULL,
                    next_attempt_at = NULL,
                    last_error = '已生成新的初始密码'
                WHERE event_key LIKE %s
                  AND status NOT IN ('sent', 'cancelled')
                """,
                (f"initial-password:{user_id}:%",),
            )

    def create(
        self,
        connection: DatabaseConnection,
        event_key: str,
        recipient: str,
        subject: str,
        ciphertext: bytes,
        expires_at: datetime,
        notification_id: int | None = None,
    ) -> None:
        """保存待发送邮件的投递资料并返回任务编号。

        Args:
            connection: 调用方当前的数据库连接。
            event_key: 识别同一通知或邮件事件的唯一业务键。
            recipient: 接收本次邮件的目标邮箱地址。
            subject: 邮件标题。
            ciphertext: 已加密并可由邮件进程解密的邮件正文。
            expires_at: 会话、凭证或任务的有效期截止时间。
            notification_id: 关联的站内消息编号，空值表示独立邮件。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO email_tasks (
                    event_key,
                    recipient_email,
                    subject,
                    payload_ciphertext,
                    payload_expires_at,
                    status,
                    next_attempt_at,
                    notification_id,
                    created_at
                )
                VALUES (
                    %s, %s, %s, %s, %s, 'pending',
                    clock_timestamp(), %s, clock_timestamp()
                )
                """,
                (event_key, recipient, subject, ciphertext, expires_at, notification_id),
            )

    def recover(self, connection: DatabaseConnection) -> None:
        """清理失效邮件并安排异常中断的投递任务重试。

        Args:
            connection: 调用方当前的数据库连接。
        """
        with connection.cursor() as cursor:
            # 第一步：取消已过期任务并清除加密正文，避免敏感信息滞留
            cursor.execute(
                """
                UPDATE email_tasks
                SET status = 'cancelled',
                    payload_ciphertext = NULL,
                    locked_until = NULL,
                    next_attempt_at = NULL,
                    last_error = '邮件已过期'
                WHERE (
                    event_key LIKE 'password-reset:%%'
                    OR event_key LIKE 'initial-password:%%'
                    OR event_key LIKE 'task-open:%%'
                    OR event_key LIKE 'rebuttal-open:%%'
                    OR event_key LIKE 'decision-published:%%'
                    OR event_key LIKE 'final-returned:%%'
                )
                  AND status NOT IN ('sent', 'cancelled')
                  AND payload_expires_at <= clock_timestamp()
                """
            )

            # 第二步：进程意外退出导致租约到期时，置为 uncertain 并按退避策略安排重试
            cursor.execute(
                """
                UPDATE email_tasks
                SET status = 'uncertain',
                    locked_until = NULL,
                    last_error = '发送进程中断，投递结果待确认',
                    next_attempt_at = CASE
                        WHEN attempt_count >= 5 THEN NULL
                        ELSE clock_timestamp() + CASE attempt_count
                            WHEN 1 THEN INTERVAL '1 minute'
                            WHEN 2 THEN INTERVAL '5 minutes'
                            WHEN 3 THEN INTERVAL '15 minutes'
                            ELSE INTERVAL '60 minutes'
                        END
                    END
                WHERE (
                    event_key LIKE 'password-reset:%%'
                    OR event_key LIKE 'initial-password:%%'
                    OR event_key LIKE 'task-open:%%'
                    OR event_key LIKE 'rebuttal-open:%%'
                    OR event_key LIKE 'decision-published:%%'
                    OR event_key LIKE 'final-returned:%%'
                )
                  AND status = 'sending'
                  AND locked_until <= clock_timestamp()
                """
            )

    def claim(self, connection: DatabaseConnection) -> ClaimedEmail | None:
        """领取一条可投递的邮件任务并保留五分钟处理期。

        Args:
            connection: 调用方当前的数据库连接。

        Returns:
            已为当前进程保留处理期限的邮件任务。没有到期任务时返回 None。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            # 优先挑选最早到期的一条候选任务
            cursor.execute(
                """
                SELECT id
                FROM email_tasks
                WHERE (
                    event_key LIKE 'password-reset:%%'
                    OR event_key LIKE 'initial-password:%%'
                    OR event_key LIKE 'task-open:%%'
                    OR event_key LIKE 'rebuttal-open:%%'
                    OR event_key LIKE 'decision-published:%%'
                    OR event_key LIKE 'final-returned:%%'
                )
                  AND status IN ('pending', 'failed', 'uncertain')
                  AND attempt_count < 5
                  AND next_attempt_at <= clock_timestamp()
                  AND payload_expires_at > clock_timestamp()
                ORDER BY next_attempt_at, id
                LIMIT 1
                """
            )
            candidate = cursor.fetchone()
            if candidate is None:
                return None

            # 条件更新保证同一任务只有一个领取者，并发竞争失败时返回 None
            cursor.execute(
                """
                UPDATE email_tasks
                SET status = 'sending',
                    attempt_count = attempt_count + 1,
                    locked_until = clock_timestamp() + INTERVAL '5 minutes',
                    next_attempt_at = NULL
                WHERE id = %s
                  AND status IN ('pending', 'failed', 'uncertain')
                  AND attempt_count < 5
                  AND next_attempt_at <= clock_timestamp()
                  AND payload_expires_at > clock_timestamp()
                RETURNING
                    id,
                    event_key,
                    recipient_email,
                    subject,
                    payload_ciphertext,
                    payload_expires_at,
                    attempt_count,
                    locked_until
                """,
                (candidate["id"],),
            )
            return cast(ClaimedEmail | None, cursor.fetchone())

    def is_current(
        self,
        connection: DatabaseConnection,
        task: ClaimedEmail,
        user_id: int,
    ) -> bool:
        """发送邮件前确认领取的任务仍具备投递资格。

        Args:
            connection: 调用方当前的数据库连接。
            task: 与本次操作有关的审稿任务资料。
            user_id: 目标用户账号的编号。

        Returns:
            满足上述条件时返回 True，否则返回 False。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT 1
                FROM email_tasks e
                JOIN users u ON u.id = %s
                WHERE e.id = %s
                  AND e.status = 'sending'
                  AND e.attempt_count = %s
                  AND e.locked_until = %s
                  AND e.locked_until > clock_timestamp()
                  AND e.payload_expires_at > clock_timestamp()
                  AND u.must_change_password = TRUE
                  AND u.email = e.recipient_email
                  AND u.initial_password_expires_at = e.payload_expires_at
                  AND NOT EXISTS (
                      SELECT 1
                      FROM email_tasks newer
                      WHERE newer.event_key LIKE %s
                        AND newer.id > e.id
                  )
                """,
                (
                    user_id,
                    task["id"],
                    task["attempt_count"],
                    task["locked_until"],
                    f"initial-password:{user_id}:%",
                ),
            )
            return cursor.fetchone() is not None

    def is_open_task_current(
        self,
        connection: DatabaseConnection,
        task: ClaimedEmail,
        task_id: int,
        check_claim: bool = True,
    ) -> bool:
        """投递前核对任务仍开放、收件人及领取期限，撤稿后的提醒取消发送。

        Args:
            connection: 调用方当前的数据库连接。
            task: 与本次操作有关的审稿任务资料。
            task_id: 目标审稿任务的编号。
            check_claim: True 时校验当前领取者仍持有邮件任务的投递权。

        Returns:
            满足上述条件时返回 True，否则返回 False。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT 1
                FROM email_tasks e
                JOIN notifications n ON n.id = e.notification_id
                JOIN review_tasks t ON t.id = n.task_id
                JOIN conferences c ON c.id = t.conference_id
                JOIN papers p ON p.id = t.paper_id
                JOIN users u ON u.id = t.reviewer_id
                WHERE e.id = %s
                  AND t.id = %s
                  AND n.recipient_id = t.reviewer_id
                  AND u.email = e.recipient_email
                  AND (
                      %s
                      OR (
                          e.status = 'sending'
                          AND e.attempt_count = %s
                          AND e.locked_until = %s
                          AND e.locked_until > clock_timestamp()
                      )
                  )
                  AND e.payload_expires_at > clock_timestamp()
                  AND t.published_at <= clock_timestamp()
                  AND c.review_starts_at <= clock_timestamp()
                  AND p.deleted_at IS NULL
                  AND p.withdrawn_at IS NULL
                  AND p.exited_at IS NULL
                """,
                (
                    task['id'],
                    task_id,
                    not check_claim,
                    task['attempt_count'],
                    task['locked_until'],
                ),
            )
            return cursor.fetchone() is not None

    def is_rebuttal_current(
        self,
        connection: DatabaseConnection,
        task: ClaimedEmail,
        paper_id: int,
        check_claim: bool = True,
    ) -> bool:
        """投递前检查论文仍有效、回复窗口和收件人，过期提醒取消发送。

        Args:
            connection: 调用方当前的数据库连接。
            task: 与本次操作有关的审稿任务资料。
            paper_id: 目标论文的编号。
            check_claim: True 时校验当前领取者仍持有邮件任务的投递权。

        Returns:
            满足上述条件时返回 True，否则返回 False。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                '''
                SELECT 1
                FROM email_tasks e
                JOIN notifications n ON n.id = e.notification_id
                JOIN papers p ON p.id = n.paper_id
                JOIN users u ON u.id = p.submitter_id
                JOIN conferences c ON c.id = p.conference_id
                WHERE e.id = %s
                  AND p.id = %s
                  AND n.message_type = 'rebuttal_open'
                  AND n.recipient_id = u.id
                  AND e.recipient_email = u.email
                  AND (
                      %s
                      OR (
                          e.status = 'sending'
                          AND e.attempt_count = %s
                          AND e.locked_until = %s
                          AND e.locked_until > clock_timestamp()
                      )
                  )
                  AND e.payload_expires_at > clock_timestamp()
                  AND p.deleted_at IS NULL
                  AND p.withdrawn_at IS NULL
                  AND p.exited_at IS NULL
                  AND c.rebuttal_starts_at <= clock_timestamp()
                  AND clock_timestamp() < COALESCE(p.special_rebuttal_due_at, c.rebuttal_due_at)
                  AND EXISTS (
                      SELECT 1
                      FROM review_tasks t
                      JOIN initial_reviews r ON r.task_id = t.id
                      WHERE t.paper_id = p.id
                        AND r.published_at IS NOT NULL
                  )
                ''',
                (
                    task['id'],
                    paper_id,
                    not check_claim,
                    task['attempt_count'],
                    task['locked_until'],
                ),
            )
            return cursor.fetchone() is not None

    def is_decision_current(
        self,
        connection: DatabaseConnection,
        task: ClaimedEmail,
        paper_id: int,
        check_claim: bool = True,
    ) -> bool:
        """结果邮件仅发给提交人，核对已发布结果及本次领取权。

        Args:
            connection: 调用方当前的数据库连接。
            task: 与本次操作有关的审稿任务资料。
            paper_id: 目标论文的编号。
            check_claim: True 时校验当前领取者仍持有邮件任务的投递权。

        Returns:
            满足上述条件时返回 True，否则返回 False。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                '''
                SELECT 1
                FROM email_tasks e
                JOIN notifications n ON n.id = e.notification_id
                JOIN paper_decisions d ON d.paper_id = n.decision_paper_id
                JOIN papers p ON p.id = d.paper_id
                JOIN users u ON u.id = p.submitter_id
                WHERE e.id = %s
                  AND p.id = %s
                  AND n.message_type = 'decision_published'
                  AND d.published_at IS NOT NULL
                  AND n.recipient_id = u.id
                  AND e.recipient_email = u.email
                  AND p.deleted_at IS NULL
                  AND p.withdrawn_at IS NULL
                  AND p.exited_at IS NULL
                  AND (
                      %s
                      OR (
                          e.status = 'sending'
                          AND e.attempt_count = %s
                          AND e.locked_until = %s
                          AND e.locked_until > clock_timestamp()
                      )
                  )
                  AND e.payload_expires_at > clock_timestamp()
                ''',
                (
                    task['id'],
                    paper_id,
                    not check_claim,
                    task['attempt_count'],
                    task['locked_until'],
                ),
            )
            return cursor.fetchone() is not None

    def is_final_return_current(
        self,
        connection: DatabaseConnection,
        task: ClaimedEmail,
        check_id: int,
        check_claim: bool = True,
    ) -> bool:
        """只发送仍待修改的本轮退回提醒，重交、退出或期限已过后取消旧邮件。

        Args:
            connection: 调用方当前的数据库连接。
            task: 与本次操作有关的审稿任务资料。
            check_id: 对应定稿退回记录的编号。
            check_claim: True 时校验当前领取者仍持有邮件任务的投递权。

        Returns:
            满足上述条件时返回 True，否则返回 False。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                '''
                SELECT 1
                FROM email_tasks e
                JOIN notifications n ON n.id = e.notification_id
                JOIN final_checks k ON k.id = n.final_check_id
                JOIN final_submissions f ON f.paper_id = k.paper_id
                JOIN papers p ON p.id = f.paper_id
                JOIN conferences c ON c.id = p.conference_id
                JOIN users u ON u.id = p.submitter_id
                WHERE e.id = %s
                  AND k.id = %s
                  AND k.result = 'return'
                  AND k.checked_version = f.content_version
                  AND n.recipient_id = u.id
                  AND e.recipient_email = u.email
                  AND p.deleted_at IS NULL
                  AND p.withdrawn_at IS NULL
                  AND p.exited_at IS NULL
                  AND GREATEST(
                      COALESCE(p.special_final_due_at, c.final_due_at),
                      COALESCE(
                          f.special_revision_due_at,
                          p.special_final_due_at,
                          c.final_due_at
                      )
                  ) > clock_timestamp()
                  AND (
                      %s
                      OR (
                          e.status = 'sending'
                          AND e.attempt_count = %s
                          AND e.locked_until = %s
                          AND e.locked_until > clock_timestamp()
                      )
                  )
                  AND e.payload_expires_at > clock_timestamp()
                ''',
                (
                    task['id'],
                    check_id,
                    not check_claim,
                    task['attempt_count'],
                    task['locked_until'],
                ),
            )
            return cursor.fetchone() is not None

    def finish(
        self,
        connection: DatabaseConnection,
        task: ClaimedEmail,
        status: Literal["sent", "failed", "uncertain", "cancelled"],
        error: str | None = None,
        retry_seconds: int | None = None,
    ) -> bool:
        """记录本次发送结果，返回是否成功更新任务。

        Args:
            connection: 调用方当前的数据库连接。
            task: 与本次操作有关的审稿任务资料。
            status: 记录所处的业务状态。
            error: 本次捕获、需要返回给调用方的异常或投递错误。
            retry_seconds: 再次投递前需要等待的秒数。

        Returns:
            本次结果已写回且仍持有处理权时返回 True。
        """
        with connection.cursor() as cursor:
            # 次数和租约共同防止旧进程覆盖新领取者的结果
            cursor.execute(
                """
                UPDATE email_tasks
                SET status = %s,
                    last_error = %s,
                    sent_at = CASE
                        WHEN %s = 'sent' THEN clock_timestamp()
                        ELSE NULL
                    END,
                    payload_ciphertext = CASE
                        WHEN %s IN ('sent', 'cancelled') THEN NULL
                        ELSE payload_ciphertext
                    END,
                    next_attempt_at = CASE
                        WHEN %s IS NULL THEN NULL
                        ELSE clock_timestamp() + %s * INTERVAL '1 second'
                    END,
                    locked_until = NULL
                WHERE id = %s
                  AND status = 'sending'
                  AND attempt_count = %s
                  AND locked_until = %s
                  AND locked_until > clock_timestamp()
                """,
                (
                    status,
                    error,
                    status,
                    status,
                    retry_seconds,
                    retry_seconds,
                    task["id"],
                    task["attempt_count"],
                    task["locked_until"],
                ),
            )
            return cursor.rowcount == 1

    def is_reset_current(
        self,
        connection: DatabaseConnection,
        task: ClaimedEmail,
        user_id: int,
        token_hash: str,
    ) -> bool:
        """发送重置邮件前确认令牌仍有效且任务仍由本次领取持有。

        Args:
            connection: 调用方当前的数据库连接。
            task: 与本次操作有关的审稿任务资料。
            user_id: 目标用户账号的编号。
            token_hash: 认证凭证的哈希值。

        Returns:
            满足上述条件时返回 True，否则返回 False。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                '''
                SELECT 1
                FROM password_reset_tokens r
                JOIN email_tasks e ON e.id = %s
                WHERE r.token_hash = %s
                  AND r.user_id = %s
                  AND r.revoked_at IS NULL
                  AND r.used_at IS NULL
                  AND r.expires_at > clock_timestamp()
                  AND e.status = %s
                  AND e.attempt_count = %s
                  AND e.locked_until > clock_timestamp()
                ''',
                (task['id'], token_hash, user_id, 'sending', task['attempt_count']),
            )
            return cursor.fetchone() is not None
