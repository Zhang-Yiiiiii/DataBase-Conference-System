"""提供会议专题与报告的数据库查询及写入。"""

from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor

from app.modules.program.schemas import Guest, Talk, TalkForm, Topic, TopicForm


class ProgramRepository:
    """访问会议专题与报告所需的数据库记录。"""
    def topics(
        self,
        connection: DatabaseConnection,
        conference_id: int,
    ) -> list[Topic]:
        """读取专题及实际报告数，实际数由关联报告计算。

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
                    p.id::text,
                    p.name,
                    p.description,
                    p.planned_talk_count,
                    p.is_published,
                    p.updated_at,
                    (
                        SELECT count(*)
                        FROM conference_talks t
                        WHERE t.topic_id = p.id
                    ) AS actual_talk_count
                FROM conference_topics p
                WHERE p.conference_id = %s
                ORDER BY p.id
                """,
                (conference_id,),
            )
            return [Topic.model_validate(row) for row in cursor.fetchall()]

    def save_topic(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        form: TopicForm,
        topic_id: int | None,
    ) -> int:
        """新增或修改专题，更新时间单调递增供版本检查。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            form: 本次新增或更新所使用的业务表单。
            topic_id: 目标会议专题的编号。

        Returns:
            本次操作统计或处理的记录数量。
        """
        values = (
            form.name,
            form.description,
            form.planned_talk_count,
            form.is_published,
        )

        with connection.cursor() as cursor:
            if topic_id is None:
                # 新增专题并返回生成的数据库编号
                cursor.execute(
                    """
                    INSERT INTO conference_topics (
                        name,
                        description,
                        planned_talk_count,
                        is_published,
                        conference_id
                    )
                    VALUES (%s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    (*values, conference_id),
                )
                row = cursor.fetchone()
                assert row is not None
                return int(row[0])

            # 修改已有专题，确保 updated_at 严格递增
            cursor.execute(
                """
                UPDATE conference_topics
                SET
                    name = %s,
                    description = %s,
                    planned_talk_count = %s,
                    is_published = %s,
                    updated_at = GREATEST(
                        clock_timestamp(),
                        updated_at + INTERVAL '1 microsecond'
                    )
                WHERE id = %s AND conference_id = %s
                """,
                (*values, topic_id, conference_id),
            )
            return topic_id

    def talks(
        self,
        connection: DatabaseConnection,
        conference_id: int,
    ) -> list[Talk]:
        """报告名称、所属专题、嘉宾、讲稿及日程在同一查询中组装。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。

        Returns:
            符合业务查询条件的记录列表，无匹配时返回空列表。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            # 关联专题、嘉宾、会议、讲稿文件与日程，同时计算对外公开可见性
            cursor.execute(
                """
                SELECT
                    t.id::text,
                    t.topic_id::text,
                    t.speaker_id::text,
                    t.title,
                    t.description,
                    t.slides_file_id::text,
                    t.slides_public,
                    t.is_published,
                    t.updated_at,
                    p.name AS topic_name,
                    u.name AS speaker_name,
                    f.original_name AS slides_name,
                    e.id::text AS schedule_id,
                    (c.is_published AND p.is_published AND t.is_published) AS publicly_visible
                FROM conference_talks t
                JOIN conference_topics p ON p.id = t.topic_id
                JOIN users u ON u.id = t.speaker_id
                JOIN conferences c ON c.id = t.conference_id
                LEFT JOIN files f ON f.id = t.slides_file_id
                LEFT JOIN schedule_events e ON e.talk_id = t.id
                WHERE t.conference_id = %s
                ORDER BY p.id, t.id
                """,
                (conference_id,),
            )
            return [Talk.model_validate(row) for row in cursor.fetchall()]

    def save_talk(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        form: TalkForm,
        talk_id: int | None,
    ) -> int:
        """保存报告内容，时间地点仍由关联日程维护。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            form: 本次新增或更新所使用的业务表单。
            talk_id: 目标主题报告的编号。

        Returns:
            本次操作统计或处理的记录数量。
        """
        values = (
            int(form.topic_id),
            int(form.speaker_id),
            form.title,
            form.description,
            int(form.slides_file_id) if form.slides_file_id else None,
            form.slides_public,
            form.is_published,
        )

        with connection.cursor() as cursor:
            if talk_id is None:
                # 新增主题报告并返回主键编号
                cursor.execute(
                    """
                    INSERT INTO conference_talks (
                        topic_id,
                        speaker_id,
                        title,
                        description,
                        slides_file_id,
                        slides_public,
                        is_published,
                        conference_id
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    (*values, conference_id),
                )
                row = cursor.fetchone()
                assert row is not None
                return int(row[0])

            # 修改已有报告，保持更新时间单调递增
            cursor.execute(
                """
                UPDATE conference_talks
                SET
                    topic_id = %s,
                    speaker_id = %s,
                    title = %s,
                    description = %s,
                    slides_file_id = %s,
                    slides_public = %s,
                    is_published = %s,
                    updated_at = GREATEST(
                        clock_timestamp(),
                        updated_at + INTERVAL '1 microsecond'
                    )
                WHERE id = %s AND conference_id = %s
                """,
                (*values, talk_id, conference_id),
            )
            return talk_id

    def guests(
        self,
        connection: DatabaseConnection,
        conference_id: int,
    ) -> list[Guest]:
        """读取会议嘉宾身份及其账号资料，删除引用数由报告表计算。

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
                    g.user_id::text,
                    u.email,
                    u.name,
                    u.gender,
                    u.institution,
                    u.department,
                    u.address,
                    u.postal_code,
                    u.homepage,
                    u.biography,
                    u.photo_file_id::text,
                    g.joined_at,
                    (
                        SELECT count(*)
                        FROM conference_talks t
                        WHERE t.conference_id = g.conference_id
                            AND t.speaker_id = g.user_id
                    ) AS talk_count
                FROM conference_guests g
                JOIN users u ON u.id = g.user_id
                WHERE g.conference_id = %s
                ORDER BY g.user_id
                """,
                (conference_id,),
            )
            return [Guest.model_validate(row) for row in cursor.fetchall()]

    def add_guest(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        user_id: int,
    ) -> None:
        """只增加会议嘉宾身份，不自动赋予审稿或管理权限。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO conference_guests (conference_id, user_id)
                VALUES (%s, %s)
                """,
                (conference_id, user_id),
            )

    def delete_topic(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        topic_id: int,
    ) -> None:
        """删除无报告引用的专题，引用检查由服务完成。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            topic_id: 目标会议专题的编号。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                DELETE FROM conference_topics
                WHERE conference_id = %s AND id = %s
                """,
                (conference_id, topic_id),
            )

    def delete_talk(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        talk_id: int,
    ) -> None:
        """删除指定会议中尚未排入活动日程的主题报告。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            talk_id: 目标主题报告的编号。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                DELETE FROM conference_talks
                WHERE conference_id = %s AND id = %s
                """,
                (conference_id, talk_id),
            )

    def delete_guest(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        user_id: int,
    ) -> None:
        """移除无报告引用的嘉宾身份，保留用户账号。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                DELETE FROM conference_guests
                WHERE conference_id = %s AND user_id = %s
                """,
                (conference_id, user_id),
            )
