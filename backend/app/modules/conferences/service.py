from app.core.database import Database
from app.modules.conferences.repository import ConferenceRepository
from psycopg2.extensions import connection as DatabaseConnection
from app.modules.users.repository import UserRepository
from app.core.errors import BusinessError
from app.modules.conferences.schemas import ConferenceCreate, ConferenceListResponse, ConferenceUpdate, ConferenceDetail
from app.modules.conferences.schemas import ConferenceTimeline, ConferenceTimelineUpdate
from app.modules.conferences.schemas import REQUIRED_CONFERENCE_CONTENT
from datetime import datetime


class ConferenceService:
    def __init__(
        self,
        database: Database,
        conference_repository: ConferenceRepository,
        user_repository: UserRepository,
    ) -> None:
        self.database = database
        self.conference_repository = conference_repository
        self.user_repository = user_repository

    def require_admin(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        user_id: int,
    ) -> None:
        """检查用户是否有权管理指定会议，无权限时抛出异常。

        connection：调用方的事务连接，本方法不单独提交事务。
        conference_id：要操作的会议编号；user_id：当前登录用户编号。
        检查通过后正常返回，调用方继续处理业务。
        """
        if not self.conference_repository.is_admin(connection, conference_id, user_id):
            raise BusinessError(
                "CONFERENCE_ADMIN_REQUIRED",
                "需要该会议的管理员权限",
                403,
            )

    def get_timeline(self, conference_id: int, user_id: int) -> ConferenceTimeline:
        """检查user_id的会议管理权限后，读取conference_id对应的时间配置。"""
        with self.database.transaction() as connection:
            self.require_admin(connection, conference_id, user_id)
            result = self.conference_repository.get_timeline(connection, conference_id)
            if result is None:
                raise BusinessError("CONFERENCE_NOT_FOUND", "会议不存在", 404)
            result.assignment_published = self.conference_repository.has_published_assignments(connection, conference_id)
            return result

    def update_timeline(
        self, conference_id: int, user_id: int, data: ConferenceTimelineUpdate, expected_etag: str,
    ) -> ConferenceTimeline:
        """检查权限、版本和日期顺序后保存时间配置。

        conference_id：会议编号；user_id：当前用户；data：完整时间表单。
        expected_etag：加载时取得的版本。锁定会议后完成检查与更新，失败时回滚。
        已发布过的会议目前支持分配发布前延长摘要及正文截止时间。
        """
        with self.database.transaction() as connection:
            self.require_admin(connection, conference_id, user_id)
            current = self.conference_repository.get_timeline(connection, conference_id, for_update=True)
            if current is None:
                raise BusinessError("CONFERENCE_NOT_FOUND", "会议不存在", 404)
            if expected_etag != f'"{current.updated_at.isoformat()}"':
                raise BusinessError("CONFERENCE_CONFLICT", "会议资料已被修改，请加载最新资料后重试", 409)
            assignment_published = self.conference_repository.has_published_assignments(connection, conference_id)
            if current.is_published or current.published_at is not None or assignment_published:
                self.validate_published_deadline_change(current, data, assignment_published)
            self.validate_timeline(data)
            # 日程写入也先锁会议；这里在同一把锁下保护已有安排的举办范围。
            with connection.cursor() as cursor:
                cursor.execute('''SELECT 1 FROM schedule_events WHERE conference_id=%s
                    AND (%s::timestamptz IS NULL OR %s::timestamptz IS NULL OR starts_at<%s OR ends_at>%s) LIMIT 1''',
                    (conference_id,data.starts_at,data.ends_at,data.starts_at,data.ends_at))
                if cursor.fetchone() is not None:
                    raise BusinessError('SCHEDULE_OUT_OF_RANGE','已有日程超出新的会议时间，请先调整日程',409)
            now = self.database.now(connection)
            if (current.paper_due_at is not None and data.paper_due_at is not None
                    and current.paper_due_at <= now < data.paper_due_at):
                self.conference_repository.reset_submission_eligibility(connection, conference_id)
            self.conference_repository.update_timeline(connection, conference_id, data)
            result = self.conference_repository.get_timeline(connection, conference_id)
            assert result is not None
            result.assignment_published = assignment_published
            return result

    def validate_published_deadline_change(
        self, current: ConferenceTimeline, data: ConferenceTimelineUpdate, assignment_published: bool,
    ) -> None:
        """检查已发布会议的投稿延期，截止前延长和截止后重新开放使用同一规则。

        current：旧配置；data：新配置；assignment_published：是否已发布评审分配。
        当前仅开放摘要和正文截止延期，其他阶段调整留待对应业务校验实现。
        """
        for field in ConferenceTimelineUpdate.model_fields:
            previous: datetime | None = getattr(current, field)
            value: datetime | None = getattr(data, field)
            if value == previous:
                continue
            if assignment_published:
                raise BusinessError("ASSIGNMENT_ALREADY_PUBLISHED", "评审分配已发布，当前不支持调整会议时间线", 409)
            if field not in {"abstract_due_at", "paper_due_at"}:
                raise BusinessError("TIMELINE_READ_ONLY", "当前仅支持延长摘要和正文截止时间", 409)
            if value is None or previous is None or value < previous:
                raise BusinessError("DEADLINE_EXTENSION_REQUIRED", "已发布会议的投稿截止时间只能延长，不能清空或提前", 422)

    def validate_timeline(self, data: ConferenceTimelineUpdate) -> None:
        """检查已填写的完整时间线，data中的时间已由请求模型检查时区。

        投稿、评审、定稿按顺序排列；报名和会议举办各自检查起止时间。
        初审截止与回复开始、复评截止与结果发布允许相同，其他相邻阶段严格递增。
        """
        self.validate_submission_timeline(
            data.submission_opens_at, data.abstract_due_at, data.paper_due_at, data.review_starts_at,
        )
        stages = [
            ("投稿开始", data.submission_opens_at), ("摘要截止", data.abstract_due_at),
            ("正文截止", data.paper_due_at), ("评审开始", data.review_starts_at),
            ("初审截止", data.initial_review_due_at), ("rebuttal开始", data.rebuttal_starts_at),
            ("rebuttal截止", data.rebuttal_due_at), ("复评截止", data.reassessment_due_at),
            ("结果发布", data.decision_publish_at), ("定稿截止", data.final_due_at),
        ]
        filled = [(label, value) for label, value in stages if value is not None]
        for index in range(1, len(filled)):
            previous_label, previous_time = filled[index - 1]
            current_label, current_time = filled[index]
            # 只对这两组相邻阶段允许相等；中间有未填写阶段时仍按严格顺序检查
            allow_equal = (previous_label, current_label) in {
                ("初审截止", "rebuttal开始"), ("复评截止", "结果发布"),
            }
            if current_time < previous_time or (current_time == previous_time and not allow_equal):
                relation = "不得早于" if allow_equal else "必须晚于"
                raise BusinessError("INVALID_TIMELINE", f"{current_label}{relation}{previous_label}", 422)
        for start_label, start, end_label, end in [
            ("报名开始", data.registration_opens_at, "报名截止", data.registration_due_at),
            ("会议开始", data.starts_at, "会议结束", data.ends_at),
        ]:
            if start is not None and end is not None and start >= end:
                raise BusinessError("INVALID_TIMELINE", f"{end_label}必须晚于{start_label}", 422)

    def get_details(self, conference_id: int, user_id: int) -> ConferenceDetail:
        """检查会议管理权限后读取资料，user_id来自当前登录会话。"""
        with self.database.transaction() as connection:
            self.require_admin(connection, conference_id, user_id)
            result = self.conference_repository.find_by_id(connection, conference_id)
            if result is None:
                raise BusinessError("CONFERENCE_NOT_FOUND", "会议不存在", 404)
            return result

    def update_details(
        self, conference_id: int, user_id: int, data: ConferenceUpdate, expected_etag: str,
    ) -> ConferenceDetail:
        """检查权限与版本后保存会议基本资料。

        conference_id：会议编号；user_id：当前用户编号；data：编辑表单。
        expected_etag：读取资料时返回的带双引号版本。检查和保存共用事务，
        锁定会议后比较版本，旧页面提交返回409，避免覆盖其他管理员的修改。
        """
        with self.database.transaction() as connection:
            self.require_admin(connection, conference_id, user_id)
            current = self.conference_repository.find_by_id(connection, conference_id, for_update=True)
            if current is None:
                raise BusinessError("CONFERENCE_NOT_FOUND", "会议不存在", 404)
            if expected_etag != f'"{current.updated_at.isoformat()}"':
                raise BusinessError("CONFERENCE_CONFLICT", "会议资料已被修改，请加载最新资料后重试", 409)
            if current.is_published:
                missing = [label for field, label in REQUIRED_CONFERENCE_CONTENT if not getattr(data, field)]
                if missing:
                    raise BusinessError("CONFERENCE_CONTENT_REQUIRED", "已发布会议需保留：" + "、".join(missing), 422)
            self.conference_repository.update_details(connection, conference_id, data)
            result = self.conference_repository.find_by_id(connection, conference_id)
            assert result is not None
            return result

    def list_managed(self, user_id: int, page: int = 1, page_size: int = 20) -> ConferenceListResponse:
        """查询当前用户负责的会议，并组装分页结果。

        user_id：路由从登录会话取得的用户编号。
        page：从1开始的页码；page_size：每页1～100条。
        列表和总数使用同一个事务连接查询。
        """
        if page < 1 or not 1 <= page_size <= 100:
            raise BusinessError("INVALID_PAGINATION", "页码必须大于等于1，每页数量须为1～100", 422)
        with self.database.transaction() as connection:
            items = self.conference_repository.list_managed(connection, user_id, page_size, (page - 1) * page_size)
            total = self.conference_repository.count_managed(connection, user_id)
        return ConferenceListResponse(items=items, total=total, page=page, page_size=page_size)

    def create_conference(self, data: ConferenceCreate) -> int:
        """创建会议及管理员关联，事务提交后返回会议编号。

        data：会议名称和选中的管理员用户编号。
        调用入口负责检查平台管理权限，本方法处理创建业务。
        """
        if len(data.admin_user_ids) < 1:
            raise BusinessError("ADMIN_REQUIRED", "会议至少需要一个管理员", 422)

        # 两个步骤共用连接，检查或插入失败时一起回滚
        with self.database.transaction() as connection:
            conference_id = self.conference_repository.create(connection, data)
            self.add_admins(connection, conference_id, data.admin_user_ids)

        return conference_id

    def add_admins(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        admin_ids: list[int],
    ) -> None:
        """检查所选账号并逐个添加会议管理员。

        connection：调用方传入的事务连接，本方法不创建或提交事务。
        conference_id：会议编号；admin_ids：要添加的用户编号列表。
        账号不存在时抛出业务异常，由外层事务回滚。
        """
        # 所有账号检查通过后，再写入管理员关联
        for user_id in admin_ids:
            user = self.user_repository.find_by_id(connection, user_id)
            if user is None:
                raise BusinessError(
                    "ADMIN_USER_NOT_FOUND",
                    f"管理员账号 {user_id} 不存在，请重新选择",
                    422,
                )

        for user_id in admin_ids:
            self.conference_repository.add_admin(connection, conference_id, user_id)

    def validate_submission_timeline(
        self,
        submission_opens_at: datetime | None,
        abstract_due_at: datetime | None,
        paper_due_at: datetime | None,
        review_starts_at: datetime | None,
    ) -> None:
        """检查已填写的投稿阶段时间是否按顺序排列。

        submission_opens_at：投稿开始；abstract_due_at：摘要截止。
        paper_due_at：正文截止；review_starts_at：评审开始。
        未填写的时间暂时跳过，顺序不合法时抛出业务异常。
        """
        timeline = [
            ("投稿开始", submission_opens_at),
            ("摘要截止", abstract_due_at),
            ("正文截止", paper_due_at),
            ("评审开始", review_starts_at),
        ]

        filled = [
            (label, value)
            for label, value in timeline
            if value is not None
        ]

        for i in range(1, len(filled)):
            previous_label, previous_time = filled[i - 1]
            current_label, current_time = filled[i]
            if current_time <= previous_time:
                raise BusinessError(
                    "INVALID_TIMELINE",
                    f"{current_label}必须晚于{previous_label}",
                    422,
                )
