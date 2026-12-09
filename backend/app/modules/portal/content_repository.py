"""定义公告、下载资料及委员会成员的数据库查询及写入。"""

from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor

from app.modules.portal.content_schemas import (
    Announcement,
    AnnouncementForm,
    Member,
    MemberForm,
    Resource,
    ResourceForm,
)


class ContentRepository:
    """访问会议门户所需的数据库记录。"""
    def announcements(
        self,
        connection: DatabaseConnection,
        conference_id: int,
    ) -> list[Announcement]:
        """读取本会议资料，排序字段由仓储固定。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。

        Returns:
            符合业务查询条件的记录列表，无匹配时返回空列表。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            # 紧急公告优先，其余按最近更新时间和编号倒序排列
            cursor.execute(
                """
                SELECT
                    id::text,
                    title,
                    content,
                    publisher_name,
                    valid_from,
                    valid_until,
                    is_urgent,
                    pdf_file_id::text,
                    is_published,
                    published_at,
                    updated_at
                FROM conference_announcements
                WHERE conference_id = %s
                ORDER BY is_urgent DESC, updated_at DESC, id DESC
                """,
                (conference_id,),
            )
            rows = cursor.fetchall()
            return [Announcement.model_validate(row) for row in rows]

    def save_announcements(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        user_id: int,
        form: AnnouncementForm,
        item_id: int | None,
    ) -> int:
        """保存指定会议的公告、有效期和所关联的附件。

        item_id 为 None 时新增，传入编号时修改。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
            form: 本次新增或更新所使用的业务表单。
            item_id: 所操作的业务记录编号。

        Returns:
            本次操作统计或处理的记录数量。
        """
        with connection.cursor() as cursor:
            if item_id is None:
                # 新增公告；若直接发布则记录当前时间为首次发布时间
                cursor.execute(
                    """
                    INSERT INTO conference_announcements (
                        title,
                        content,
                        publisher_name,
                        valid_from,
                        valid_until,
                        is_urgent,
                        pdf_file_id,
                        is_published,
                        conference_id,
                        created_by,
                        published_at
                    )
                    VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        CASE WHEN %s THEN clock_timestamp() ELSE NULL END
                    )
                    RETURNING id
                    """,
                    (
                        form.title,
                        form.content,
                        form.publisher_name,
                        form.valid_from,
                        form.valid_until,
                        form.is_urgent,
                        form.pdf_file_id,
                        form.is_published,
                        conference_id,
                        user_id,
                        form.is_published,
                    ),
                )
                row = cursor.fetchone()
                assert row is not None
                item_id = int(row[0])
            else:
                # 修改公告；保留既有首次发布时间，并确保 updated_at 单调递增供版本校验
                cursor.execute(
                    """
                    UPDATE conference_announcements
                    SET
                        title = %s,
                        content = %s,
                        publisher_name = %s,
                        valid_from = %s,
                        valid_until = %s,
                        is_urgent = %s,
                        pdf_file_id = %s,
                        is_published = %s,
                        published_at = CASE
                            WHEN %s THEN COALESCE(published_at, clock_timestamp())
                            ELSE published_at
                        END,
                        updated_at = GREATEST(
                            clock_timestamp(),
                            updated_at + INTERVAL '1 microsecond'
                        )
                    WHERE id = %s AND conference_id = %s
                    """,
                    (
                        form.title,
                        form.content,
                        form.publisher_name,
                        form.valid_from,
                        form.valid_until,
                        form.is_urgent,
                        form.pdf_file_id,
                        form.is_published,
                        form.is_published,
                        item_id,
                        conference_id,
                    ),
                )

            return item_id

    def delete_announcements(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        item_id: int,
    ) -> None:
        """删除指定会议对应的公告内容和附件引用。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            item_id: 所操作的业务记录编号。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                DELETE FROM conference_announcements
                WHERE conference_id = %s AND id = %s
                """,
                (conference_id, item_id),
            )

    def resources(
        self,
        connection: DatabaseConnection,
        conference_id: int,
    ) -> list[Resource]:
        """读取本会议资料，排序字段由仓储固定。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。

        Returns:
            符合业务查询条件的记录列表，无匹配时返回空列表。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """
                SELECT
                    id::text,
                    title,
                    description,
                    file_id::text,
                    display_order,
                    is_published,
                    published_at,
                    updated_at
                FROM conference_resources
                WHERE conference_id = %s
                ORDER BY display_order, id
                """,
                (conference_id,),
            )
            rows = cursor.fetchall()
            return [Resource.model_validate(row) for row in rows]

    def save_resources(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        user_id: int,
        form: ResourceForm,
        item_id: int | None,
    ) -> int:
        """保存公开下载资料的介绍、展示顺序和文件引用。

        item_id 为 None 时新增，传入编号时修改。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
            form: 本次新增或更新所使用的业务表单。
            item_id: 所操作的业务记录编号。

        Returns:
            本次操作统计或处理的记录数量。
        """
        with connection.cursor() as cursor:
            if item_id is None:
                # 新增公开资料；若同时发布则写入发布时间
                cursor.execute(
                    """
                    INSERT INTO conference_resources (
                        title,
                        description,
                        file_id,
                        display_order,
                        is_published,
                        conference_id,
                        created_by,
                        published_at
                    )
                    VALUES (
                        %s, %s, %s, %s, %s, %s, %s,
                        CASE WHEN %s THEN clock_timestamp() ELSE NULL END
                    )
                    RETURNING id
                    """,
                    (
                        form.title,
                        form.description,
                        form.file_id,
                        form.display_order,
                        form.is_published,
                        conference_id,
                        user_id,
                        form.is_published,
                    ),
                )
                row = cursor.fetchone()
                assert row is not None
                item_id = int(row[0])
            else:
                # 修改公开资料；首次发布时间保留，更新时间严格递增
                cursor.execute(
                    """
                    UPDATE conference_resources
                    SET
                        title = %s,
                        description = %s,
                        file_id = %s,
                        display_order = %s,
                        is_published = %s,
                        published_at = CASE
                            WHEN %s THEN COALESCE(published_at, clock_timestamp())
                            ELSE published_at
                        END,
                        updated_at = GREATEST(
                            clock_timestamp(),
                            updated_at + INTERVAL '1 microsecond'
                        )
                    WHERE id = %s AND conference_id = %s
                    """,
                    (
                        form.title,
                        form.description,
                        form.file_id,
                        form.display_order,
                        form.is_published,
                        form.is_published,
                        item_id,
                        conference_id,
                    ),
                )

            return item_id

    def delete_resources(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        item_id: int,
    ) -> None:
        """删除指定会议的下载资料记录及对应文件引用。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            item_id: 所操作的业务记录编号。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                DELETE FROM conference_resources
                WHERE conference_id = %s AND id = %s
                """,
                (conference_id, item_id),
            )

    def members(
        self,
        connection: DatabaseConnection,
        conference_id: int,
    ) -> list[Member]:
        """读取本会议资料，排序字段由仓储固定。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。

        Returns:
            符合业务查询条件的记录列表，无匹配时返回空列表。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            # 1. 查询本会议的成员基础资料
            cursor.execute(
                """
                SELECT
                    id::text,
                    user_id::text,
                    name,
                    homepage_url,
                    biography,
                    display_order
                FROM conference_members
                WHERE conference_id = %s
                ORDER BY display_order, id
                """,
                (conference_id,),
            )
            rows = cursor.fetchall()

            # 2. 逐条补齐每位成员对应的职务列表
            for row in rows:
                cursor.execute(
                    """
                    SELECT position_name
                    FROM conference_member_positions
                    WHERE member_id = %s
                    ORDER BY position_name
                    """,
                    (row['id'],),
                )
                row['positions'] = [item['position_name'] for item in cursor.fetchall()]

            return [Member.model_validate(row) for row in rows]

    def save_members(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        user_id: int,
        form: MemberForm,
        item_id: int | None,
    ) -> int:
        """保存会议主席或委员会成员的资料及所任职务。

        item_id 为 None 时新增，传入编号时修改。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
            form: 本次新增或更新所使用的业务表单。
            item_id: 所操作的业务记录编号。

        Returns:
            本次操作统计或处理的记录数量。
        """
        with connection.cursor() as cursor:
            # 1. 新增或更新成员主表记录
            if item_id is None:
                cursor.execute(
                    """
                    INSERT INTO conference_members (
                        user_id,
                        name,
                        homepage_url,
                        biography,
                        display_order,
                        conference_id
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    (
                        form.user_id,
                        form.name,
                        form.homepage_url,
                        form.biography,
                        form.display_order,
                        conference_id,
                    ),
                )
                row = cursor.fetchone()
                assert row is not None
                item_id = int(row[0])
            else:
                cursor.execute(
                    """
                    UPDATE conference_members
                    SET
                        user_id = %s,
                        name = %s,
                        homepage_url = %s,
                        biography = %s,
                        display_order = %s
                    WHERE id = %s AND conference_id = %s
                    """,
                    (
                        form.user_id,
                        form.name,
                        form.homepage_url,
                        form.biography,
                        form.display_order,
                        item_id,
                        conference_id,
                    ),
                )

            # 2. 全量重建成员职务关联
            cursor.execute(
                """
                DELETE FROM conference_member_positions
                WHERE member_id = %s
                """,
                (item_id,),
            )
            for position in form.positions:
                cursor.execute(
                    """
                    INSERT INTO conference_member_positions (member_id, position_name)
                    VALUES (%s, %s)
                    """,
                    (item_id, position),
                )

            return item_id

    def delete_members(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        item_id: int,
    ) -> None:
        """删除指定会议门户中的成员资料及关联职务。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            item_id: 所操作的业务记录编号。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                DELETE FROM conference_members
                WHERE conference_id = %s AND id = %s
                """,
                (conference_id, item_id),
            )
