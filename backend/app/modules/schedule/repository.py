"""提供会议日程的数据库查询及写入。"""

from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor

from app.modules.schedule.schemas import ScheduleEvent, ScheduleForm, TalkOption


class ScheduleRepository:
    """访问会议日程所需的数据库记录。"""
    def events(
        self,
        connection: DatabaseConnection,
        conference_id: int,
    ) -> list[ScheduleEvent]:
        """按时间读取日程，报告标题和嘉宾从关联报告取得；父项下架时隐藏公开内容。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。

        Returns:
            符合业务查询条件的记录列表，无匹配时返回空列表。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            # 关联会议、报告、专题和主讲人，实时计算日程项的公开可见状态
            cursor.execute(
                """
                SELECT
                    e.id::text,
                    e.event_type,
                    e.talk_id::text,
                    e.name,
                    e.starts_at,
                    e.ends_at,
                    e.location,
                    e.is_published,
                    COALESCE(t.title, e.name) AS title,
                    t.speaker_id::text,
                    u.name AS speaker_name,
                    (
                        c.is_published
                        AND e.is_published
                        AND (
                            e.event_type = 'activity'
                            OR (t.is_published AND p.is_published)
                        )
                    ) AS publicly_visible
                FROM schedule_events e
                JOIN conferences c ON c.id = e.conference_id
                LEFT JOIN conference_talks t
                    ON t.id = e.talk_id AND t.conference_id = e.conference_id
                LEFT JOIN conference_topics p
                    ON p.id = t.topic_id AND p.conference_id = t.conference_id
                LEFT JOIN users u ON u.id = t.speaker_id
                WHERE e.conference_id = %s
                ORDER BY e.starts_at, e.ends_at, e.id
                """,
                (conference_id,),
            )
            return [ScheduleEvent.model_validate(row) for row in cursor.fetchall()]

    def talks(
        self,
        connection: DatabaseConnection,
        conference_id: int,
    ) -> list[TalkOption]:
        """选择器只提供本会议报告，发布日程前要求报告和专题均已发布。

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
                    t.id::text,
                    t.title,
                    t.speaker_id::text,
                    COALESCE(u.name, '未填写姓名') AS speaker_name,
                    p.name AS topic_name,
                    (t.is_published AND p.is_published) AS can_publish
                FROM conference_talks t
                JOIN conference_topics p
                    ON p.id = t.topic_id AND p.conference_id = t.conference_id
                JOIN users u ON u.id = t.speaker_id
                WHERE t.conference_id = %s
                ORDER BY t.id
                """,
                (conference_id,),
            )
            return [TalkOption.model_validate(row) for row in cursor.fetchall()]

    def conflicts(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        form: ScheduleForm,
        speaker_id: str | None,
        exclude_id: int = 0,
    ) -> list[str]:
        """查询重叠且地点或嘉宾相同的活动，返回用于提示的活动名称。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            form: 本次新增或更新所使用的业务表单。
            speaker_id: 担任主题报告主讲人的账号编号。
            exclude_id: 修改时应从查询或冲突检查中排除的记录编号。

        Returns:
            与该时段重叠且使用同一场地或嘉宾的活动名称。
        """
        with connection.cursor() as cursor:
            # 最多取 5 条冲突活动名称，便于前端提示而不致信息过长
            cursor.execute(
                """
                SELECT COALESCE(t.title, e.name)
                FROM schedule_events e
                LEFT JOIN conference_talks t ON t.id = e.talk_id
                WHERE e.conference_id = %s
                    AND e.id <> %s
                    AND e.starts_at < %s
                    AND e.ends_at > %s
                    AND (
                        lower(trim(e.location)) = lower(trim(%s))
                        OR t.speaker_id = %s
                    )
                ORDER BY e.starts_at, e.id
                LIMIT 5
                """,
                (
                    conference_id,
                    exclude_id,
                    form.ends_at,
                    form.starts_at,
                    form.location,
                    int(speaker_id) if speaker_id else None,
                ),
            )
            return [str(row[0]) for row in cursor.fetchall()]

    def save(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        form: ScheduleForm,
        event_id: int | None,
    ) -> int:
        """写入已通过校验的日程；新增返回数据库编号，修改保持原编号。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            form: 本次新增或更新所使用的业务表单。
            event_id: 目标会议日程活动的编号。

        Returns:
            本次操作统计或处理的记录数量。
        """
        values = (
            form.event_type,
            int(form.talk_id) if form.talk_id else None,
            form.name,
            form.starts_at,
            form.ends_at,
            form.location,
            form.is_published,
        )

        with connection.cursor() as cursor:
            if event_id is None:
                # 新增日程活动并返回数据库生成的主键
                cursor.execute(
                    """
                    INSERT INTO schedule_events (
                        event_type,
                        talk_id,
                        name,
                        starts_at,
                        ends_at,
                        location,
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

            # 更新已有日程活动
            cursor.execute(
                """
                UPDATE schedule_events
                SET
                    event_type = %s,
                    talk_id = %s,
                    name = %s,
                    starts_at = %s,
                    ends_at = %s,
                    location = %s,
                    is_published = %s
                WHERE id = %s AND conference_id = %s
                """,
                (*values, event_id, conference_id),
            )
            return event_id

    def delete(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        event_id: int,
    ) -> None:
        """删除当前会议活动，关联报告资料保留。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            event_id: 目标会议日程活动的编号。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                DELETE FROM schedule_events
                WHERE id = %s AND conference_id = %s
                """,
                (event_id, conference_id),
            )
