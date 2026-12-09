"""提供参会报名的业务操作。"""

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
    """处理参会报名的业务操作。

    Attributes:
        database: 提供应用数据库连接和事务的对象。
        repository: 负责当前模块与数据库读写的业务仓储。
        conferences: 供当前业务查询会议配置及管理身份的依赖。
        permissions: 提供文件访问与上传关联权限检查的仓储。
    """
    def __init__(self, database: Database, repository: RegistrationRepository) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            database: 提供应用数据库连接和事务的对象。
            repository: 负责当前模块与数据库读写的业务仓储。
        """
        self.database = database
        self.repository = repository
        self.conferences = ConferenceRepository()
        self.permissions = DiscussionRepository()

    def conference(self, connection: DatabaseConnection, conference_id: int, admin_id: int | None = None) -> ConferenceTimeline:
        """查询报名所属会议并核验管理侧的操作权限。

        admin_id 有值时检查对应用户是否管理这场会议。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            admin_id: 当前执行会议管理操作的管理员账号编号。

        Returns:
            当前报名对应的会议资料及其报名窗口。

        Raises:
            BusinessError: 会议不存在或无管理权限。
        """
        conference = self.conferences.get_timeline(connection, conference_id, for_update=True)
        if conference is None or (admin_id is not None and not self.permissions.is_admin(connection, conference_id, admin_id)):
            raise BusinessError('CONFERENCE_NOT_FOUND', '会议不存在或无管理权限', 404)
        return conference

    @staticmethod
    def local_date(value: datetime | None) -> date | None:
        """将会议和报名时间换算为对应的北京时间日期。

        Args:
            value: 待校验或清洗的输入值。

        Returns:
            输入时间按北京时间换算后的日期，未配置时间时返回 None。
        """
        return value.astimezone(timezone(timedelta(hours=8))).date() if value else None

    @staticmethod
    def etag(conference: ConferenceTimeline, record: RegistrationRecord | None) -> str:
        """报名记录与会议时间安排共同构成 SHA-256 乐观锁版本。

        Args:
            conference: 当前业务所依据的会议资料和有效阶段时间。
            record: 当前关联的业务记录，空值表示尚未建立。

        Returns:
            根据当前业务状态生成的编辑版本。
        """
        content = conference.model_dump_json() + (record.model_dump_json() if record else 'empty')
        return '"' + hashlib.sha256(content.encode()).hexdigest() + '"'

    def response(self, conference: ConferenceTimeline, record: RegistrationRecord | None, now: datetime) -> RegistrationDetail:
        """整理当前报名记录、开放状态和停止报名的原因。

        Args:
            conference: 当前业务所依据的会议资料和有效阶段时间。
            record: 当前关联的业务记录，空值表示尚未建立。
            now: 判定业务窗口所使用的当前时间。

        Returns:
            供界面展示的业务详情和当前可执行的操作。
        """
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
        """校验参会起止日期必须落在会议举办日期闭区间内（本人与管理员代改共用）。

        Args:
            conference: 当前业务所依据的会议资料和有效阶段时间。
            form: 本次新增或更新所使用的业务表单。

        Raises:
            BusinessError: 参会日期必须位于会议举办日期内。
        """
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
        """处理参会者查看报名、修改报名和取消报名。

        form 为 None 且 cancel 为 False 时仅读取，传入 form 时保存，cancel 为 True 时取消。admin_id
        为 None 时按本人入口处理，传入时允许管理员代改既有报名及其状态。首次报名或恢复报名时发送站内确认消息。

        Args:
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
            form: 为 None 且 cancel 为 False 时读取，传入表单时保存。
            expected_etag: 调用方上次读取记录时得到的编辑版本。
            cancel: True 时取消本人报名，False 时按读取或保存模式处理。
            admin_id: 为 None 时按参会者本人处理，传入编号时按管理员权限代办。
            status: 记录所处的业务状态。

        Returns:
            二元组，依次为报名详情及其编辑版本。尚未报名时，详情包含会议报名窗口。

        Raises:
            BusinessError: 报名记录不存在、报名资料或会议安排已变化，请重新加载。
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
        """查询本人报名记录或管理员负责的会议报名名单。

        conference_id 为空时查询本人记录，传入时查询指定会议名单。

        Args:
            user_id: 目标用户账号的编号。
            page: 从 1 开始的页码。
            page_size: 每页最多返回的记录数。
            conference_id: 目标会议的编号。
            status: 记录所处的业务状态。

        Returns:
            当前页记录、匹配总数和分页信息。
        """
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
        """转义可能被表格软件解释为公式的报名导出内容。

        Args:
            value: 待校验或清洗的输入值。

        Returns:
            可导出到表格文件且不会被当作公式运行的单元格文字。
        """
        return "'" + value if value.lstrip().startswith(('=', '+', '-', '@')) or value.startswith(('\t', '\r', '\n')) else value

    def export(self, conference_id: int, user_id: int, status: str) -> bytes:
        """按当前状态筛选导出 UTF-8 BOM 格式的参会报名名单 CSV。

        Args:
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
            status: 记录所处的业务状态。

        Returns:
            带 UTF-8 BOM 的报名名单 CSV 字节内容。
        """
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
