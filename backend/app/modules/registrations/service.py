import csv
import hashlib
from datetime import date, datetime, timezone, timedelta
from io import StringIO
from psycopg2.extensions import connection as DatabaseConnection
from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.conferences.repository import ConferenceRepository
from app.modules.conferences.schemas import ConferenceTimeline
from app.modules.reviews.discussion_repository import DiscussionRepository
from app.modules.registrations.repository import RegistrationRepository
from app.modules.registrations.schemas import RegistrationForm, RegistrationRecord, RegistrationStatus, RegistrationDetail, RegistrationPage


class RegistrationService:
    def __init__(self, database: Database, repository: RegistrationRepository) -> None:
        self.database = database
        self.repository = repository
        self.conferences = ConferenceRepository()
        self.permissions = DiscussionRepository()

    def conference(self, connection: DatabaseConnection, conference_id: int, admin_id: int | None = None) -> ConferenceTimeline:
        """锁定会议，管理员操作时同时核对该会议管理身份。"""
        conference = self.conferences.get_timeline(connection,conference_id,for_update=True)
        if conference is None or (admin_id is not None and not self.permissions.is_admin(connection,conference_id,admin_id)):
            raise BusinessError('CONFERENCE_NOT_FOUND','会议不存在或无管理权限',404)
        return conference

    @staticmethod
    def local_date(value: datetime | None) -> date | None:
        """会议举办日期按北京时间取日期，避免UTC跨日影响参会日期。"""
        return value.astimezone(timezone(timedelta(hours=8))).date() if value else None

    @staticmethod
    def etag(conference: ConferenceTimeline, record: RegistrationRecord | None) -> str:
        """报名资料及会议安排共同构成版本，防止旧页面覆盖管理员修改。"""
        content = conference.model_dump_json() + (record.model_dump_json() if record else 'empty')
        return '"'+hashlib.sha256(content.encode()).hexdigest()+'"'

    def response(self, conference: ConferenceTimeline, record: RegistrationRecord | None, now: datetime) -> RegistrationDetail:
        """返回本人报名状态和窗口，未报名时由前端用个人资料预填。"""
        reason = None
        if not conference.is_published:
            reason = '会议尚未发布或已下架'
        elif conference.registration_opens_at is None or conference.registration_due_at is None or conference.starts_at is None or conference.ends_at is None:
            reason = '报名时间尚未配置完整'
        elif now < conference.registration_opens_at:
            reason = '报名尚未开始'
        elif now >= conference.registration_due_at:
            reason = '报名已截止，请联系会议管理员处理变更'
        return RegistrationDetail(conference_id=str(conference.id),conference_name=conference.name,
            state=record.status if record else 'not_registered',record=record,can_edit=reason is None,lock_reason=reason,
            registration_opens_at=conference.registration_opens_at,registration_due_at=conference.registration_due_at,
            conference_start_date=self.local_date(conference.starts_at),conference_end_date=self.local_date(conference.ends_at))

    def validate_dates(self, conference: ConferenceTimeline, form: RegistrationForm) -> None:
        """参会起止日期必须位于会议举办日期内，管理员代改也使用同一规则。"""
        start, end = self.local_date(conference.starts_at), self.local_date(conference.ends_at)
        if start is None or end is None or not start <= form.attendance_start_date <= form.attendance_end_date <= end:
            raise BusinessError('ATTENDANCE_DATES_INVALID','参会日期必须位于会议举办日期内',422)

    def process(self, conference_id: int, user_id: int, form: RegistrationForm | None = None,
                expected_etag: str | None = None, cancel: bool = False, admin_id: int | None = None,
                status: RegistrationStatus = 'active') -> tuple[RegistrationDetail,str]:
        """读取、报名、取消或代改，会议锁内完成权限、期限、版本及快照保存。

        user_id是报名人，admin_id有值表示管理员代改已有记录；本人不能传入他人编号。
        cancel用于本人取消；form为空且cancel为False表示读取。确认消息与报名一起提交。
        """
        with self.database.transaction() as connection:
            conference = self.conference(connection,conference_id,admin_id)
            record = self.repository.find(connection,conference_id,user_id)
            if record is None and (admin_id is not None or not conference.is_published):
                raise BusinessError('REGISTRATION_NOT_FOUND','报名记录不存在',404)
            now = self.database.now(connection)
            state = self.response(conference,record,now)
            if form is None and not cancel:
                return state,self.etag(conference,record)
            if admin_id is None and not state.can_edit:
                raise BusinessError('REGISTRATION_LOCKED',state.lock_reason or '报名已锁定',409)
            # 重复取消保留取消时间，不能误取消之后恢复的有效报名。
            if cancel and (record is None or record.status == 'cancelled'):
                return state,self.etag(conference,record)
            if expected_etag != self.etag(conference,record):
                raise BusinessError('REGISTRATION_CONFLICT','报名资料或会议安排已变化，请重新加载',409)
            if cancel:
                assert record is not None
                form = RegistrationForm.model_validate({name:getattr(record,name) for name in RegistrationForm.model_fields})
                status = 'cancelled'
            else:
                assert form is not None
                self.validate_dates(conference,form)
            # 相同内容和状态不重复写入，也不会再发确认消息。
            same = record is not None and record.status == status and all(getattr(record,name)==getattr(form,name) for name in RegistrationForm.model_fields)
            if not same:
                self.repository.save(connection,conference_id,user_id,form,status,now,record)
                record = self.repository.find(connection,conference_id,user_id)
            return self.response(conference,record,now),self.etag(conference,record)

    def list_records(self, user_id: int, page: int, page_size: int, conference_id: int | None = None,
                     status: str = '') -> RegistrationPage:
        """本人仅查自己的报名；提供会议编号时先检查会议管理权限。"""
        with self.database.transaction() as connection:
            if conference_id is not None:
                self.conference(connection,conference_id,user_id)
            return self.repository.list_records(connection,conference_id,None if conference_id is not None else user_id,status,page,page_size)

    @staticmethod
    def csv_cell(value: str) -> str:
        """名单作为文本导出，避免姓名、电话等被表格软件解释为公式。"""
        return "'"+value if value.lstrip().startswith(('=','+','-','@')) or value.startswith(('\t','\r','\n')) else value

    def export(self, conference_id: int, user_id: int, status: str) -> bytes:
        """按管理员当前状态筛选导出CSV，会议锁下读取同一批名单。

        首版名单规模较小，直接生成内存CSV；BOM便于Excel识别中文。
        """
        with self.database.transaction() as connection:
            self.conference(connection,conference_id,user_id)
            page = self.repository.list_records(connection,conference_id,None,status,1,1)
            records = self.repository.list_records(connection,conference_id,None,status,1,max(1,page.total)).items
        output = StringIO(newline='')
        writer = csv.writer(output)
        writer.writerow(['姓名','邮箱','电话','单位','二级单位','参会开始','参会结束','备注','状态'])
        for record in records:
            writer.writerow([self.csv_cell(str(value)) for value in [record.name,record.email,record.phone,record.institution,
                record.department,record.attendance_start_date,record.attendance_end_date,record.remarks or '',
                '有效' if record.status == 'active' else '已取消']])
        return output.getvalue().encode('utf-8-sig')
