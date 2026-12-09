"""提供会议专家管理的数据库查询及写入。"""

from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor

from app.modules.reviewers.schemas import (
    ReviewerConference,
    ReviewerCreate,
    ReviewerImportData,
    ReviewerItem,
    ReviewerKeyword,
    ReviewerProfile,
    ReviewerProfileUpdate,
)


class ReviewerRepository:
    """保存会议身份，姓名等通用资料仍从用户表读取。"""

    def profile(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        user_id: int,
    ) -> ReviewerProfile | None:
        """查询本会议审稿人的容量、领域和已占用任务数。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。

        Returns:
            该审稿人在指定会议的领域和容量资料。没有此会议身份时返回 None。
        """
        with connection.cursor() as cursor:
            # 1. 锁定审稿人在本会议的身份行并读取审稿容量上限
            cursor.execute(
                """
                SELECT review_capacity
                FROM conference_reviewers
                WHERE conference_id = %s AND user_id = %s
                FOR UPDATE
                """,
                (conference_id, user_id),
            )
            row = cursor.fetchone()
            if row is None:
                return None
            capacity = int(row[0])

            # 2. 统计当前未停止的有效评审任务数，用于计算剩余可用容量
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM review_tasks t
                JOIN papers p ON p.id = t.paper_id
                WHERE t.conference_id = %s
                  AND t.reviewer_id = %s
                  AND p.deleted_at IS NULL
                  AND p.withdrawn_at IS NULL
                  AND p.exited_at IS NULL
                """,
                (conference_id, user_id),
            )
            count = cursor.fetchone()
            assert count is not None
            assigned = int(count[0])

            # 3. 读取该会议下配置的研究领域关键词
            cursor.execute(
                """
                SELECT keyword_zh, keyword_en
                FROM reviewer_keywords
                WHERE conference_id = %s AND reviewer_id = %s
                ORDER BY normalized_en
                """,
                (conference_id, user_id),
            )
            keywords = [
                ReviewerKeyword(keyword_zh=item[0], keyword_en=item[1])
                for item in cursor.fetchall()
            ]

            return ReviewerProfile(
                review_capacity=capacity,
                keywords=keywords,
                assigned_count=assigned,
                remaining_capacity=max(0, capacity - assigned),
            )

    def update_profile(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        user_id: int,
        data: ReviewerProfileUpdate,
    ) -> None:
        """更新指定审稿人在该会议的容量和领域关键词。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
            data: 此次请求中待校验并处理的业务表单。
        """
        with connection.cursor() as cursor:
            # 更新审稿容量
            cursor.execute(
                """
                UPDATE conference_reviewers
                SET review_capacity = %s
                WHERE conference_id = %s AND user_id = %s
                """,
                (data.review_capacity, conference_id, user_id),
            )

            # 整批替换审稿领域关键词
            cursor.execute(
                """
                DELETE FROM reviewer_keywords
                WHERE conference_id = %s AND reviewer_id = %s
                """,
                (conference_id, user_id),
            )
            for keyword in data.keywords:
                cursor.execute(
                    """
                    INSERT INTO reviewer_keywords (
                        conference_id,
                        reviewer_id,
                        keyword_zh,
                        keyword_en,
                        normalized_en
                    )
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (
                        conference_id,
                        user_id,
                        keyword.keyword_zh,
                        keyword.keyword_en,
                        keyword.keyword_en.lower(),
                    ),
                )

    def own_conferences(
        self,
        connection: DatabaseConnection,
        user_id: int,
        limit: int,
        offset: int,
    ) -> tuple[list[ReviewerConference], int]:
        """返回本人拥有审稿身份的会议，下架不取消已有身份。

        Args:
            connection: 调用方当前的数据库连接。
            user_id: 目标用户账号的编号。
            limit: 最多返回或处理的记录数。
            offset: 分页查询时跳过的记录数。

        Returns:
            二元组，依次为本页参与审稿的会议和符合条件的会议总数。
        """
        with connection.cursor() as cursor:
            # 分页查询本人担任审稿人的会议列表
            cursor.execute(
                """
                SELECT c.id, c.name
                FROM conference_reviewers r
                JOIN conferences c ON c.id = r.conference_id
                WHERE r.user_id = %s
                ORDER BY c.id DESC
                LIMIT %s OFFSET %s
                """,
                (user_id, limit, offset),
            )
            items = [
                ReviewerConference(conference_id=str(row[0]), conference_name=row[1])
                for row in cursor.fetchall()
            ]

            # 统计总数
            cursor.execute(
                'SELECT COUNT(*) FROM conference_reviewers WHERE user_id = %s',
                (user_id,),
            )
            row = cursor.fetchone()
            assert row is not None
            return items, int(row[0])

    def find(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        user_id: int,
    ) -> ReviewerItem | None:
        """查询某用户在指定会议的审稿人身份。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。

        Returns:
            该账号在指定会议中的审稿人资料。没有该身份时返回 None。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """
                SELECT
                    r.user_id,
                    u.email,
                    u.name,
                    u.institution,
                    u.department,
                    r.review_capacity,
                    r.joined_at
                FROM conference_reviewers r
                JOIN users u ON u.id = r.user_id
                WHERE r.conference_id = %s AND r.user_id = %s
                """,
                (conference_id, user_id),
            )
            row = cursor.fetchone()
            if row is None:
                return None
            return ReviewerItem.model_validate({**row, 'user_id': str(row['user_id'])})

    def initialize_profile(
        self,
        connection: DatabaseConnection,
        user_id: int,
        data: ReviewerCreate,
    ) -> None:
        """为本次新建账号填写基本资料；调用方不能用于已有用户。

        Args:
            connection: 调用方当前的数据库连接。
            user_id: 目标用户账号的编号。
            data: 此次请求中待校验并处理的业务表单。
        """
        with connection.cursor() as cursor:
            # 写入姓名与单位等必填基本资料
            cursor.execute(
                """
                UPDATE users
                SET name = %s,
                    institution = %s,
                    department = %s,
                    updated_at = clock_timestamp()
                WHERE id = %s
                """,
                (data.name, data.institution, data.department, user_id),
            )

            # 批量导入场景下补齐扩展个人资料字段
            if isinstance(data, ReviewerImportData):
                cursor.execute(
                    """
                    UPDATE users
                    SET gender = %s,
                        postal_code = %s,
                        address = %s,
                        homepage = %s,
                        biography = %s
                    WHERE id = %s
                    """,
                    (
                        data.gender,
                        data.postal_code,
                        data.address,
                        data.homepage,
                        data.biography,
                        user_id,
                    ),
                )

    def add(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        user_id: int,
    ) -> None:
        """增加会议身份，容量默认为 0，等待审稿人完善会议资料。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO conference_reviewers (conference_id, user_id)
                VALUES (%s, %s)
                """,
                (conference_id, user_id),
            )

    def list_page(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        limit: int,
        offset: int,
    ) -> tuple[list[ReviewerItem], int]:
        """按加入顺序分页读取本会议审稿人，同时返回总数。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            limit: 最多返回或处理的记录数。
            offset: 分页查询时跳过的记录数。

        Returns:
            二元组，依次为本页审稿人资料和本会议的审稿人总数。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            # 按加入时间与用户 ID 倒序分页查询审稿人
            cursor.execute(
                """
                SELECT
                    r.user_id,
                    u.email,
                    u.name,
                    u.institution,
                    u.department,
                    r.review_capacity,
                    r.joined_at
                FROM conference_reviewers r
                JOIN users u ON u.id = r.user_id
                WHERE r.conference_id = %s
                ORDER BY r.joined_at DESC, r.user_id DESC
                LIMIT %s OFFSET %s
                """,
                (conference_id, limit, offset),
            )
            items = [
                ReviewerItem.model_validate({**row, 'user_id': str(row['user_id'])})
                for row in cursor.fetchall()
            ]

            # 统计本会议审稿人总数
            cursor.execute(
                """
                SELECT COUNT(*) AS total
                FROM conference_reviewers
                WHERE conference_id = %s
                """,
                (conference_id,),
            )
            count = cursor.fetchone()
            assert count is not None
            return items, int(count['total'])
