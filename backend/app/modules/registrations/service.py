import csv
import hashlib
from datetime import date, datetime, timedelta, timezone
from io import StringIO

from psycopg2.extensions import connection as DatabaseConnection

from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.conferences.repository import ConferenceRepository
from app.modules.conferences.schemas import ConferenceTimeline
from app.modules.registrations.repository import RegistrationRepository
from app.modules.registrations.schemas import (
    RegistrationDetail,
    RegistrationForm,
    RegistrationPage,
    RegistrationRecord,
    RegistrationStatus,
)
from app.modules.reviews.discussion_repository import DiscussionRepository


class RegistrationService:
    def __init__(self, database: Database, repository: RegistrationRepository) -> None:
        self.database = database
        self.repository = repository
        self.conferences = ConferenceRepository()
        self.permissions = DiscussionRepository()

    def conference(self, connection: DatabaseConnection, conference_id: int, admin_id: int | None = None) -> ConferenceTimeline:
        """锁定会议行；若传入 admin_id（管理端操作）则同步校验该会议管理身份。"""
        conference = self.conferences.get_timeline(connection, conference_id, for_update=True)
        if conference is None or (admin_id is not None and not self.permissions.is_admin(connection, conference_id, admin_id)):
            raise BusinessError('CONFERENCE_NOT_FOUND', '会议不存在或无管理权限', 404)
        return conference

    @staticmethod
    def local_date(value: datetime | None) -> date | None:
        """按北京时间（UTC+8）截取日期，避免 UTC 跨日导致参会起止日期差一天。"""
        return value.astimezone(timezone(timedelta(hours=8))).date() if value else None

    @staticmethod
    def etag(conference: ConferenceTimeline, record: RegistrationRecord | None) -> str:
        """报名记录与会议时间安排共同构成 SHA-256 乐观锁版本。"""
        content = conference.model_dump_json() + (record.model_dump_json() if record else 'empty')
        return '"' + hashlib.sha256(content.encode()).hexdigest() + '"'

    def response(self, conference: ConferenceTimeline, record: RegistrationRecord | None, now: datetime) -> RegistrationDetail:
        """推算当前报名窗口是否开放及锁定原因（未报名时由前端用个人资料自动预填）。"""
        reason = None
        if not conference.is_published:
            reason = '会议尚未发布或已下架'
        elif (
            conference.registration_opens_at is None
            or conference.registration_due_at is None
            or conference.starts_at is None
            or conference.ends_at is None
        ):
            reason = '报名时间尚未配置完整'
        elif now < conference.registration_opens_at:
            reason = '报名尚未开始'
        elif now >= conference.registration_due_at:
            reason = '报名已截止，请联系会议管理员处理变更'

        return RegistrationDetail(
            conference_id=str(conference.id),
            conference_name=conference.name,
            state=record.status if record else 'not_registered',  # 三态：active / cancelled / not_registered
            record=record,
            can_edit=reason is None,
            lock_reason=reason,
            registration_opens_at=conference.registration_opens_at,
            registration_due_at=conference.registration_due_at,
            conference_start_date=self.local_date(conference.starts_at),
            conference_end_date=self.local_date(conference.ends_at),
        )

    def validate_dates(self, conference: ConferenceTimeline, form: RegistrationForm) -> None:
        """校验参会起止日期必须落在会议举办日期闭区间内（本人与管理员代改共用）。"""
        start, end = self.local_date(conference.starts_at), self.local_date(conference.ends_at)
        if start is None or end is None or not start <= form.attendance_start_date <= form.attendance_end_date <= end:
            raise BusinessError('ATTENDANCE_DATES_INVALID', '参会日期必须位于会议举办日期内', 422)

    def process(
        self,
        conference_id: int,
        user_id: int,
        form: RegistrationForm | None = None,
        expected_etag: str | None = None,
        cancel: bool = False,
        admin_id: int | None = None,
        status: RegistrationStatus = 'active',
    ) -> tuple[RegistrationDetail, str]:
        """在会议行锁内统一处理报名读取、新建/修改、本人取消与管理员代改。

        报名写入与站内确认消息在同一事务提交；内容与状态无变化时跳过写入。
        """
        with self.database.transaction() as connection:
            # 1. 锁会议行并读取当前报名记录（管理员代改或会议未公开时，不存在记录直接 404）
            conference = self.conference(connection, conference_id, admin_id)
            record = self.repository.find(connection, conference_id, user_id)
            if record is None and (admin_id is not None or not conference.is_published):
                raise BusinessError('REGISTRATION_NOT_FOUND', '报名记录不存在', 404)

            now = self.database.now(connection)
            state = self.response(conference, record, now)

            # 2. 纯读取请求直接返回当前状态与 ETag
            if form is None and not cancel:
                return state, self.etag(conference, record)

            # 3. 本人写操作受报名时间窗口限制（管理员代改不受截止窗口限制）
            if admin_id is None and not state.can_edit:
                raise BusinessError('REGISTRATION_LOCKED', state.lock_reason or '报名已锁定', 409)

            # 重复取消时直接幂等返回，保留原取消时间
            if cancel and (record is None or record.status == 'cancelled'):
                return state, self.etag(conference, record)

            # 4. 校验乐观锁版本，防并发覆盖
            if expected_etag != self.etag(conference, record):
                raise BusinessError('REGISTRATION_CONFLICT', '报名资料或会议安排已变化，请重新加载', 409)

            # 5. 区分“取消报名”与“提交/修改报名”两分支
            if cancel:
                assert record is not None
                form = RegistrationForm.model_validate({name: getattr(record, name) for name in RegistrationForm.model_fields})
                status = 'cancelled'
            else:
                assert form is not None
                self.validate_dates(conference, form)

            # 6. 若内容与状态均未改变则跳过写库与重复发信；否则落库并刷新记录
            same = (
                record is not None
                and record.status == status
                and all(getattr(record, name) == getattr(form, name) for name in RegistrationForm.model_fields)
            )
            if not same:
                self.repository.save(connection, conference_id, user_id, form, status, now, record)
                record = self.repository.find(connection, conference_id, user_id)

            return self.response(conference, record, now), self.etag(conference, record)

    def list_records(
        self,
        user_id: int,
        page: int,
        page_size: int,
        conference_id: int | None = None,
        status: str = '',
    ) -> RegistrationPage:
        """分页查报名记录：传 conference_id 为管理员查本会议名单，否则查本人所有报名。"""
        with self.database.transaction() as connection:
            if conference_id is not None:
                self.conference(connection, conference_id, user_id)
            return self.repository.list_records(
                connection,
                conference_id,
                None if conference_id is not None else user_id,
                status,
                page,
                page_size,
            )

    @staticmethod
    def csv_cell(value: str) -> str:
        """防 CSV 公式注入：以 =/+/-/@ 或制表换行开头的单元格前加单引号，避免 Excel 当公式执行。"""
        return "'" + value if value.lstrip().startswith(('=', '+', '-', '@')) or value.startswith(('\t', '\r', '\n')) else value

    def export(self, conference_id: int, user_id: int, status: str) -> bytes:
        """按当前状态筛选导出 UTF-8 BOM 格式的参会报名名单 CSV。"""
        # 1. 在会议行锁下一次性读取全部符合条件的报名记录
        with self.database.transaction() as connection:
            self.conference(connection, conference_id, user_id)
            page = self.repository.list_records(connection, conference_id, None, status, 1, 1)
            records = self.repository.list_records(connection, conference_id, None, status, 1, max(1, page.total)).items

        # 2. 写入内存 CSV 并对每个单元格做防公式注入转义，带 BOM 便于 Excel 识别中文
        output = StringIO(newline='')
        writer = csv.writer(output)
        writer.writerow(['姓名', '邮箱', '电话', '单位', '二级单位', '参会开始', '参会结束', '备注', '状态'])
        for record in records:
            writer.writerow(
                [
                    self.csv_cell(str(value))
                    for value in [
                        record.name,
                        record.email,
                        record.phone,
                        record.institution,
                        record.department,
                        record.attendance_start_date,
                        record.attendance_end_date,
                        record.remarks or '',
                        '有效' if record.status == 'active' else '已取消',
                    ]
                ]
            )
        return output.getvalue().encode('utf-8-sig')
