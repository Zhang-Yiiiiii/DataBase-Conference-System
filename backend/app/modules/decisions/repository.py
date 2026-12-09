"""提供录用决定的数据库查询及写入。"""

from datetime import datetime

from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor

from app.modules.decisions.schemas import DecisionContext, DecisionForm, DecisionRecord, ReviewSummary
from app.modules.reviews.discussion_schemas import DiscussionPaper
from app.modules.reviews.reassessment import ReassessmentForm


class DecisionRepository:
    """访问录用决定所需的数据库记录。"""
    def load(self, connection: DatabaseConnection, paper: DiscussionPaper) -> DecisionContext:
        """查询论文的有效期限、录用决定和各任务的复评进度。

        Args:
            connection: 调用方当前的数据库连接。
            paper: 本次处理的论文及其业务状态。

        Returns:
            论文的评审数据、有效期限、已记录决定和复评进度。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            # 1. 读取论文资格、退出状态与三个有效截止时间（优先取论文例外延期，否则沿用会议默认时间）
            cursor.execute(
                '''
                SELECT p.eligibility,
                       COALESCE(p.special_reassessment_due_at, c.reassessment_due_at) AS reassessment_due_at,
                       COALESCE(p.special_decision_publish_at, c.decision_publish_at) AS decision_publish_at,
                       COALESCE(p.special_final_due_at, c.final_due_at) AS final_due_at,
                       p.exited_at,
                       p.exit_reason
                FROM papers p
                JOIN conferences c ON c.id = p.conference_id
                WHERE p.id = %s
                ''',
                (paper.id,),
            )
            row = cursor.fetchone()
            assert row is not None

            # 2. 读取当前是否已保存过录用决定记录
            cursor.execute(
                'SELECT decision, reason, confirmed_at, published_at, updated_at FROM paper_decisions WHERE paper_id = %s',
                (paper.id,),
            )
            record = cursor.fetchone()

            # 3. 汇总本论文所有已发布评审任务的初审提交状态与复评结果
            cursor.execute(
                '''
                SELECT t.id::text AS task_id,
                       t.anonymous_code,
                       (i.submitted_at IS NOT NULL) AS initial_submitted,
                       r.recommendation,
                       r.reason,
                       r.updated_at
                FROM review_tasks t
                LEFT JOIN initial_reviews i ON i.task_id = t.id
                LEFT JOIN review_reassessments r ON r.task_id = t.id
                WHERE t.paper_id = %s AND t.published_at IS NOT NULL
                ORDER BY t.id
                ''',
                (paper.id,),
            )
            reviews = [
                ReviewSummary(
                    task_id=item['task_id'],
                    anonymous_code=item['anonymous_code'],
                    initial_submitted=item['initial_submitted'],
                    reassessment=(
                        ReassessmentForm(recommendation=item['recommendation'], reason=item['reason'])
                        if item['recommendation']
                        else None
                    ),
                    updated_at=item['updated_at'],
                )
                for item in cursor.fetchall()
            ]

            return DecisionContext(
                paper=paper,
                **row,
                record=DecisionRecord.model_validate(record) if record else None,
                reviews=reviews,
            )

    def confirm(
        self,
        connection: DatabaseConnection,
        paper_id: int,
        user_id: int,
        form: DecisionForm,
        now: datetime,
        exists: bool,
    ) -> None:
        """保存或修改人工录用决定（修改仅作用于尚未发布的决定）。

        Args:
            connection: 调用方当前的数据库连接。
            paper_id: 目标论文的编号。
            user_id: 目标用户账号的编号。
            form: 本次新增或更新所使用的业务表单。
            now: 判定业务窗口所使用的当前时间。
            exists: 是否已存在匹配的业务记录。
        """
        with connection.cursor() as cursor:
            if exists:
                # 使用 GREATEST 保证即使同微秒内连续修改，updated_at 仍严格递增
                cursor.execute(
                    """
                    UPDATE paper_decisions
                    SET decision = %s,
                        reason = %s,
                        confirmed_by = %s,
                        confirmed_at = %s,
                        updated_at = GREATEST(%s, updated_at + INTERVAL '1 microsecond')
                    WHERE paper_id = %s
                    """,
                    (form.decision, form.reason, user_id, now, now, paper_id),
                )
            else:
                cursor.execute(
                    '''
                    INSERT INTO paper_decisions(paper_id, decision, reason, confirmed_by, confirmed_at, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ''',
                    (paper_id, form.decision, form.reason, user_id, now, now),
                )

    def due_papers(self, connection: DatabaseConnection) -> list[int]:
        """扫描已到结果发布时间、但尚未发布决定的有效论文（供后台定时任务调用）。

        Args:
            connection: 调用方当前的数据库连接。

        Returns:
            符合业务查询条件的记录列表，无匹配时返回空列表。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                '''
                SELECT p.id
                FROM papers p
                JOIN conferences c ON c.id = p.conference_id
                LEFT JOIN paper_decisions d ON d.paper_id = p.id
                WHERE p.eligibility = 'eligible'
                  AND p.deleted_at IS NULL
                  AND p.withdrawn_at IS NULL
                  AND p.exited_at IS NULL
                  AND COALESCE(p.special_decision_publish_at, c.decision_publish_at) <= clock_timestamp()
                  AND d.published_at IS NULL
                ORDER BY p.id
                '''
            )
            return [row[0] for row in cursor.fetchall()]

    def publish(self, connection: DatabaseConnection, paper_id: int, now: datetime) -> None:
        """写入结果发布时间，仅在尚未发布时生效，不覆盖人工决定内容。

        Args:
            connection: 调用方当前的数据库连接。
            paper_id: 目标论文的编号。
            now: 判定业务窗口所使用的当前时间。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                'UPDATE paper_decisions SET published_at = GREATEST(%s, confirmed_at) WHERE paper_id = %s AND published_at IS NULL',
                (now, paper_id),
            )

    def notify_author(self, connection: DatabaseConnection, state: DecisionContext) -> int:
        """向论文提交者写入首次发布录用决定的站内通知。

        Args:
            connection: 调用方当前的数据库连接。
            state: 用于本次判断的业务状态和关联资料。

        Returns:
            所创建记录的内部编号。
        """
        assert state.record is not None
        label = '录用' if state.record.decision == 'accept' else '未录用'

        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO notifications(
                    conference_id, recipient_id, event_key, message_type, title, content, decision_paper_id
                )
                VALUES (%s, %s, %s, 'decision_published', '论文结果已发布', %s, %s)
                RETURNING id
                """,
                (
                    state.paper.conference_id,
                    state.paper.submitter_id,
                    f'decision-published:{state.paper.id}',
                    f'论文 {state.paper.paper_number} 的结果为{label}，请在我的论文中查看决定理由。',
                    state.paper.id,
                ),
            )
            row = cursor.fetchone()
            assert row is not None
            return int(row[0])

    def exit(
        self,
        connection: DatabaseConnection,
        paper_id: int,
        user_id: int,
        reason: str,
        now: datetime,
    ) -> None:
        """记录录用后退出状态与原因，保留原有决定和评审历史供审计。

        Args:
            connection: 调用方当前的数据库连接。
            paper_id: 目标论文的编号。
            user_id: 目标用户账号的编号。
            reason: 产生当前业务状态或执行操作的具体原因。
            now: 判定业务窗口所使用的当前时间。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE papers
                SET exited_at = %s,
                    exited_by = %s,
                    exit_reason = %s,
                    updated_at = GREATEST(%s, updated_at + INTERVAL '1 microsecond')
                WHERE id = %s
                """,
                (now, user_id, reason, now, paper_id),
            )
