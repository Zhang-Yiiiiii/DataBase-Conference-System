"""提供会议管理的数据库查询及写入。"""

from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor
from app.modules.conferences.schemas import ConferenceCreate, ConferenceListItem, ConferenceUpdate, ConferenceDetail
from app.modules.conferences.schemas import ConferenceTimeline, ConferenceTimelineUpdate

class ConferenceRepository:

    """访问会议管理所需的数据库记录。"""
    def has_published_assignments(self, connection: DatabaseConnection, conference_id: int) -> bool:
        """检查会议是否已经发布评审方案或审稿任务。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。

        Returns:
            满足上述条件时返回 True，否则返回 False。
        """
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT 1 FROM review_assignment_plans
                WHERE conference_id=%s AND first_published_at IS NOT NULL
                UNION ALL
                SELECT 1 FROM review_tasks
                WHERE conference_id=%s AND published_at IS NOT NULL
                LIMIT 1
            """, (conference_id, conference_id))
            return cursor.fetchone() is not None

    def reset_submission_eligibility(self, connection: DatabaseConnection, conference_id: int) -> None:
        """正文重新开放后，将有效论文的送审资格改为待检查。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
        """
        with connection.cursor() as cursor:
            cursor.execute("""
                UPDATE papers SET eligibility='pending', eligibility_checked_at=NULL,
                    updated_at=clock_timestamp()
                WHERE conference_id=%s AND eligibility<>'pending'
                  AND deleted_at IS NULL AND withdrawn_at IS NULL AND exited_at IS NULL
            """, (conference_id,))

    def get_timeline(
        self, connection: DatabaseConnection, conference_id: int, for_update: bool = False,
    ) -> ConferenceTimeline | None:
        """查询指定会议的投稿、评审及活动时间配置。

        for_update 为 True 时供调用方在当前事务内修改时间配置。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            for_update: True 时保留该记录的写锁至当前事务结束。

        Returns:
            该会议的投稿、评审、活动和报名时间配置。未找到时返回 None。
        """
        query = """
            SELECT id, name, is_published, published_at, updated_at,
                submission_opens_at, abstract_due_at, paper_due_at, review_starts_at,
                initial_review_due_at, rebuttal_starts_at, rebuttal_due_at,
                reassessment_due_at, decision_publish_at, final_due_at,
                registration_opens_at, registration_due_at, starts_at, ends_at
            FROM conferences WHERE id = %s
        """
        if for_update:
            query += " FOR UPDATE"
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(query, (conference_id,))
            row = cursor.fetchone()
            if row is None:
                return None
            return ConferenceTimeline.model_validate({**row, "id": str(row["id"])})

    def update_timeline(
        self, connection: DatabaseConnection, conference_id: int, data: ConferenceTimelineUpdate,
    ) -> None:
        """保存完整时间配置及新版本，保留会议其他字段。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            data: 此次请求中待校验并处理的业务表单。
        """
        with connection.cursor() as cursor:
            cursor.execute("""
                UPDATE conferences SET submission_opens_at=%s, abstract_due_at=%s,
                    paper_due_at=%s, review_starts_at=%s, initial_review_due_at=%s,
                    rebuttal_starts_at=%s, rebuttal_due_at=%s, reassessment_due_at=%s,
                    decision_publish_at=%s, final_due_at=%s, registration_opens_at=%s,
                    registration_due_at=%s, starts_at=%s, ends_at=%s,
                    updated_at=clock_timestamp()
                WHERE id=%s
            """, (data.submission_opens_at, data.abstract_due_at, data.paper_due_at,
                  data.review_starts_at, data.initial_review_due_at, data.rebuttal_starts_at,
                  data.rebuttal_due_at, data.reassessment_due_at, data.decision_publish_at,
                  data.final_due_at, data.registration_opens_at, data.registration_due_at,
                  data.starts_at, data.ends_at, conference_id))

    def find_by_id(
        self, connection: DatabaseConnection, conference_id: int, for_update: bool = False,
    ) -> ConferenceDetail | None:
        """根据会议编号查询会议资料及当前的发布状态。

        for_update 为 True 时保留会议记录的写锁至事务结束。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            for_update: True 时保留该记录的写锁至当前事务结束。

        Returns:
            指定会议已保存的基本资料及发布状态。未找到时返回 None。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            query = """
                SELECT id, name, introduction, call_for_papers, writing_requirements,
                       venue, accommodation_info, transport_info, is_published, updated_at
                FROM conferences WHERE id = %s
            """
            if for_update:
                query += " FOR UPDATE"
            cursor.execute(query, (conference_id,))
            row = cursor.fetchone()
            if row is None:
                return None
            return ConferenceDetail.model_validate({**row, "id": str(row["id"])})

    def update_details(self, connection: DatabaseConnection, conference_id: int, data: ConferenceUpdate) -> None:
        """更新基本资料及版本，事务由调用方提交。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            data: 此次请求中待校验并处理的业务表单。
        """
        with connection.cursor() as cursor:
            cursor.execute("""
                UPDATE conferences SET name=%s, introduction=%s, call_for_papers=%s,
                    writing_requirements=%s, venue=%s, accommodation_info=%s,
                    transport_info=%s, updated_at=clock_timestamp()
                WHERE id=%s
            """, (data.name, data.introduction, data.call_for_papers, data.writing_requirements,
                  data.venue, data.accommodation_info, data.transport_info, conference_id))

    def list_managed(
        self, connection: DatabaseConnection, user_id: int, limit: int, offset: int,
    ) -> list[ConferenceListItem]:
        """分页查询用户负责的会议，包含未发布会议。

        Args:
            connection: 调用方当前的数据库连接。
            user_id: 目标用户账号的编号。
            limit: 最多返回或处理的记录数。
            offset: 分页查询时跳过的记录数。

        Returns:
            符合业务查询条件的记录列表，无匹配时返回空列表。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("""
                SELECT c.id, c.name, c.is_published
                FROM conferences AS c
                JOIN conference_admins AS ca ON ca.conference_id = c.id
                WHERE ca.user_id = %s
                ORDER BY c.id DESC
                LIMIT %s OFFSET %s
            """, (user_id, limit, offset))
            return [ConferenceListItem(id=str(row["id"]), name=row["name"],
                                       is_published=row["is_published"])
                    for row in cursor.fetchall()]

    def count_managed(self, connection: DatabaseConnection, user_id: int) -> int:
        """统计指定用户当前负责管理的全部会议数量。

        Args:
            connection: 调用方当前的数据库连接。
            user_id: 目标用户账号的编号。

        Returns:
            本次操作统计或处理的记录数量。
        """
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM conference_admins WHERE user_id = %s", (user_id,))
            row = cursor.fetchone()
            assert row is not None
            return int(row[0])

    def create(self, connection: DatabaseConnection, data: ConferenceCreate) -> int:
        """创建未发布的会议，返回数据库生成的会议编号。

        Args:
            connection: 调用方当前的数据库连接。
            data: 此次请求中待校验并处理的业务表单。

        Returns:
            所创建记录的内部编号。
        """
        with connection.cursor() as cursor:
            cursor.execute("""
            INSERT INTO conferences(name, is_published)
            VALUES (%s, FALSE) RETURNING id
            """, (data.name,))

            row = cursor.fetchone()
            assert row is not None
            return row[0]

    def add_admin(self, connection: DatabaseConnection, conference_id: int, admin_id: int) -> int:
        """为会议添加一位管理员，成功时返回插入行数 1。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            admin_id: 当前执行会议管理操作的管理员账号编号。

        Returns:
            本次操作统计或处理的记录数量。
        """
        with connection.cursor() as cursor:
            cursor.execute("""
            INSERT INTO conference_admins(conference_id, user_id)
            VALUES (%s, %s)
    """, (conference_id, admin_id))

        return cursor.rowcount

    def is_admin(self, connection: DatabaseConnection, conference_id: int, user_id: int) -> bool:
        """判断指定用户是否具有目标会议的管理身份。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。

        Returns:
            满足上述条件时返回 True，否则返回 False。
        """
        with connection.cursor() as cursor:
            cursor.execute("""
            SELECT 1 
            FROM conference_admins  
            WHERE conference_id = %s AND user_id = %s        
            """, (conference_id, user_id))
            return cursor.fetchone() is not None
