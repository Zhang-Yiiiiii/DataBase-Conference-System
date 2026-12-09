"""提供参会报名的数据库查询及写入。"""

from datetime import datetime
from uuid import uuid4

from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor

from app.modules.registrations.schemas import (
    RegistrationForm,
    RegistrationPage,
    RegistrationRecord,
    RegistrationStatus,
)

# 报名记录公共查询片段（关联会议名称，供单条查询与分页列表复用）
SELECT_RECORD = """
SELECT
    r.conference_id::text,
    r.user_id::text,
    c.name AS conference_name,
    r.name,
    r.email,
    r.phone,
    r.institution,
    r.department,
    r.attendance_start_date,
    r.attendance_end_date,
    r.remarks,
    r.status,
    r.created_at,
    r.updated_at,
    r.cancelled_at
FROM conference_registrations r
JOIN conferences c ON c.id = r.conference_id
"""


class RegistrationRepository:
    """访问参会报名所需的数据库记录。"""
    def find(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        user_id: int,
    ) -> RegistrationRecord | None:
        """按会议与账号读取唯一报名记录。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。

        Returns:
            用户在该会议的报名记录。尚未报名时返回 None。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                SELECT_RECORD + ' WHERE r.conference_id = %s AND r.user_id = %s',
                (conference_id, user_id),
            )
            row = cursor.fetchone()
            return RegistrationRecord.model_validate(row) if row else None

    def save(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        user_id: int,
        form: RegistrationForm,
        status: RegistrationStatus,
        now: datetime,
        current: RegistrationRecord | None,
    ) -> None:
        """保存报名快照，恢复报名复用原主键及首次登记时间。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
            form: 本次新增或更新所使用的业务表单。
            status: 记录所处的业务状态。
            now: 判定业务窗口所使用的当前时间。
            current: 调用方读取的当前业务记录或修改前的状态。
        """
        values = (
            form.name,
            str(form.email),
            form.phone,
            form.institution,
            form.department,
            form.attendance_start_date,
            form.attendance_end_date,
            form.remarks,
            status,
        )
        # 维持取消状态时保留原取消时间，新取消则记录当前时间，激活则清空
        cancelled_at = (
            (current.cancelled_at if current and current.status == 'cancelled' else now)
            if status == 'cancelled'
            else None
        )

        with connection.cursor() as cursor:
            # 1. 新增或更新报名记录
            if current is None:
                cursor.execute(
                    """
                    INSERT INTO conference_registrations (
                        name,
                        email,
                        phone,
                        institution,
                        department,
                        attendance_start_date,
                        attendance_end_date,
                        remarks,
                        status,
                        conference_id,
                        user_id,
                        created_at,
                        updated_at,
                        cancelled_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (*values, conference_id, user_id, now, now, cancelled_at),
                )
            else:
                cursor.execute(
                    """
                    UPDATE conference_registrations
                    SET
                        name = %s,
                        email = %s,
                        phone = %s,
                        institution = %s,
                        department = %s,
                        attendance_start_date = %s,
                        attendance_end_date = %s,
                        remarks = %s,
                        status = %s,
                        updated_at = GREATEST(%s, updated_at + INTERVAL '1 microsecond'),
                        cancelled_at = %s
                    WHERE conference_id = %s AND user_id = %s
                    """,
                    (*values, now, cancelled_at, conference_id, user_id),
                )

            # 2. 首次报名或取消后恢复生效时，写入站内报名确认通知
            if status == 'active' and (current is None or current.status == 'cancelled'):
                cursor.execute(
                    """
                    INSERT INTO notifications (
                        conference_id,
                        recipient_id,
                        event_key,
                        message_type,
                        title,
                        content,
                        registration_user_id
                    )
                    VALUES (
                        %s,
                        %s,
                        %s,
                        'registration_confirmed',
                        '参会报名成功',
                        '报名已生效，可在我的参会报名中查看资料。',
                        %s
                    )
                    """,
                    (
                        conference_id,
                        user_id,
                        f'registration:{conference_id}:{user_id}:{uuid4().hex}',
                        user_id,
                    ),
                )

    def list_records(
        self,
        connection: DatabaseConnection,
        conference_id: int | None,
        user_id: int | None,
        status: str,
        page: int,
        page_size: int,
    ) -> RegistrationPage:
        """分页查询指定用户或指定会议的参会报名记录。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
            status: 记录所处的业务状态。
            page: 从 1 开始的页码。
            page_size: 每页最多返回的记录数。

        Returns:
            当前页记录、匹配总数和分页信息。
        """
        where = ' WHERE (%s = 0 OR r.conference_id = %s) AND (%s = 0 OR r.user_id = %s)'
        scope = (conference_id or 0, conference_id or 0, user_id or 0, user_id or 0)

        # 1. 统计当前范围内的有效报名数与按状态筛选后的总条数
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM conference_registrations r"
                + where
                + " AND r.status = 'active'",
                scope,
            )
            count = cursor.fetchone()
            assert count is not None
            active = int(count[0])

            # openGauss A兼容模式将空字符串视为NULL，用布尔值表达“不筛选”。
            where += ' AND (%s = TRUE OR r.status = %s)'
            cursor.execute(
                'SELECT count(*) FROM conference_registrations r' + where,
                (*scope, status == '', status),
            )
            count = cursor.fetchone()
            assert count is not None
            total = int(count[0])

        # 2. 按报名创建时间倒序分页读取明细
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                SELECT_RECORD
                + where
                + ' ORDER BY r.created_at DESC, r.conference_id, r.user_id LIMIT %s OFFSET %s',
                (*scope, status == '', status, page_size, (page - 1) * page_size),
            )
            items = [RegistrationRecord.model_validate(row) for row in cursor.fetchall()]

        return RegistrationPage(
            items=items,
            total=total,
            active_count=active,
            page=page,
            page_size=page_size,
        )
