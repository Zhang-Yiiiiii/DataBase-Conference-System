from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor
from app.modules.conferences.schemas import ConferenceCreate, ConferenceListItem, ConferenceUpdate, ConferenceDetail
from app.modules.conferences.schemas import ConferenceTimeline, ConferenceTimelineUpdate

class ConferenceRepository:

    def has_published_assignments(self, connection: DatabaseConnection, conference_id: int) -> bool:
        """检查会议是否发布过分配方案或评审任务，connection为当前事务连接。"""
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

        connection：与时间调整共用的事务；conference_id：重新开放的会议。
        保留论文内容及撤稿等事实，新的正文截止后由投稿模块重新检查资格。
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
        """读取会议时间配置，不存在时返回None。

        connection：当前事务连接；conference_id：会议编号。
        for_update：保存前锁定会议行，供服务层检查版本及发布状态。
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

        connection：服务层事务连接；conference_id：会议编号；data：校验后的时间表单。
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
        """读取会议基本资料，不存在时返回None。

        connection：服务层事务连接；conference_id：会议编号。
        for_update：修改时锁住会议记录，供服务层在锁内比较版本。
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

        conference_id：会议编号；data：已校验的编辑表单；connection：当前事务连接。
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

        connection：服务层的事务连接；user_id：当前登录用户编号。
        limit：本页数量；offset：跳过的数量。按编号倒序返回，未匹配时返回空列表。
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
        """统计user_id负责的会议总数，connection由服务层传入。"""
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM conference_admins WHERE user_id = %s", (user_id,))
            row = cursor.fetchone()
            assert row is not None
            return int(row[0])

    def create(self, connection: DatabaseConnection, data: ConferenceCreate) -> int:
        """创建未发布的会议，返回数据库生成的会议编号。

        connection：服务层传入的事务连接，由服务层统一提交或回滚。
        data：创建会议的请求模型，这一步使用其中的会议名称。
        """
        with connection.cursor() as cursor:
            cursor.execute("""
            INSERT INTO conferences(name, is_published)
            VALUES (%s, FALSE) RETURNING id
            """,(data.name,))

            row = cursor.fetchone()
            assert row is not None
            return row[0]

    def add_admin(self, connection: DatabaseConnection, conference_id: int, admin_id: int) -> int:
        """为会议添加一位管理员，成功时返回插入行数 1。

        connection：与创建会议共用的事务连接。
        conference_id：会议编号；admin_id：要添加的管理员用户编号。
        返回的数量表示当前事务内已插入的记录数，最终保存由服务层提交事务。
        """
        with connection.cursor() as cursor:
            cursor.execute("""
            INSERT INTO conference_admins(conference_id, user_id)
            VALUES (%s, %s)
    """, (conference_id, admin_id))

        return cursor.rowcount

    def is_admin(self, connection: DatabaseConnection, conference_id: int, user_id: int) -> bool:
        """
        检查用户是否是某一个会议的管理员
        conference_id：会议编号
        user_id：用户编号
        返回bool类型
        """
        with connection.cursor() as cursor:
            cursor.execute("""
            SELECT 1 
            FROM conference_admins  
            WHERE conference_id = %s AND user_id = %s        
            """,(conference_id, user_id))
            return cursor.fetchone() is not None
