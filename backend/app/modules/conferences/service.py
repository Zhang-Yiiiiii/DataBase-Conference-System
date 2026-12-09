"""提供会议管理的业务操作。"""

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
    """处理会议管理的业务操作。

    Attributes:
        database: 提供应用数据库连接和事务的对象。
        conference_repository: 会议资料、阶段配置与管理身份的数据仓储。
        user_repository: 账号及个人资料的数据仓储。
    """
    def __init__(
        self,
        database: Database,
        conference_repository: ConferenceRepository,
        user_repository: UserRepository,
    ) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            database: 提供应用数据库连接和事务的对象。
            conference_repository: 会议资料、阶段配置与管理身份的数据仓储。
            user_repository: 账号及个人资料的数据仓储。
        """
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

        检查通过后正常返回，调用方继续处理业务。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。

        Raises:
            BusinessError: 需要该会议的管理员权限。
        """
        if not self.conference_repository.is_admin(connection, conference_id, user_id):
            raise BusinessError(
                "CONFERENCE_ADMIN_REQUIRED",
                "需要该会议的管理员权限",
                403,
            )

    def get_timeline(self, conference_id: int, user_id: int) -> ConferenceTimeline:
        """允许本会议管理员查询当前各阶段时间配置。

        Args:
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。

        Returns:
            管理员当前可以查看的时间配置与评审分配发布状态。

        Raises:
            BusinessError: 会议不存在。
        """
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
        """会议管理员调整投稿、评审及会务活动的时间配置。

        已发布会议在分配发布前仅可延长摘要和正文截止时间。正文重新开放后，有效论文须重新检查送审资格。

        Args:
            conference_id: 目标会议编号。
            user_id: 当前操作的会议管理员用户编号。
            data: 完整的会议时间线更新表单。
            expected_etag: 页面加载时取得的带双引号版本。

        Returns:
            保存后的最新 ConferenceTimeline（附带 assignment_published 标记）。

        Raises:
            BusinessError: 会议不存在、会议资料已被修改，请加载最新资料后重试、已有日程超出新的会议时间，请先调整日程。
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
                    (conference_id, data.starts_at, data.ends_at, data.starts_at, data.ends_at))
                if cursor.fetchone() is not None:
                    raise BusinessError('SCHEDULE_OUT_OF_RANGE', '已有日程超出新的会议时间，请先调整日程', 409)
            # 若原正文截止已过但新截止延至未来，将有效论文资格重置为 pending 待重查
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
        """校验已发布会议的时间线修改：分配发布前仅允许延长摘要和正文截止时间。

        Args:
            current: 锁内读取的旧时间线。
            data: 本次提交的新时间线。
            assignment_published: 该会议是否已发布评审分配。

        Raises:
            BusinessError: 评审分配已发布，当前不支持调整会议时间线、当前仅支持延长摘要和正文截止时间、已发布会议的投稿截止时间只能延
                长，不能清空或提前。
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
        """校验会议已配置的投稿、评审及参会时段顺序。

        初审截止可等于作者回复开始，复评截止可等于结果发布时间。

        Args:
            data: 待校验的会议时间线表单（时间字段已由模型校验带时区）。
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
        """允许本会议管理员查询指定会议的基础资料。

        Args:
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。

        Returns:
            供界面展示的业务详情和当前可执行的操作。

        Raises:
            BusinessError: 会议不存在。
        """
        with self.database.transaction() as connection:
            self.require_admin(connection, conference_id, user_id)
            result = self.conference_repository.find_by_id(connection, conference_id)
            if result is None:
                raise BusinessError("CONFERENCE_NOT_FOUND", "会议不存在", 404)
            return result

    def update_details(
        self, conference_id: int, user_id: int, data: ConferenceUpdate, expected_etag: str,
    ) -> ConferenceDetail:
        """会议管理员保存会议的介绍、征文和会务资料。

        已发布会议的必填资料须保持完整。

        Args:
            conference_id: 目标会议编号。
            user_id: 当前操作的会议管理员用户编号。
            data: 会议基本资料编辑表单。
            expected_etag: 读取资料时取得的带双引号版本。

        Returns:
            更新后的最新 ConferenceDetail。

        Raises:
            BusinessError: 会议不存在、会议资料已被修改，请加载最新资料后重试。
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

        列表和总数使用同一个事务连接查询。

        Args:
            user_id: 目标用户账号的编号。
            page: 从 1 开始的页码。
            page_size: 每页最多返回的记录数。

        Returns:
            当前页记录、匹配总数和分页信息。

        Raises:
            BusinessError: 页码必须大于等于1，每页数量须为1～100。
        """
        if page < 1 or not 1 <= page_size <= 100:
            raise BusinessError("INVALID_PAGINATION", "页码必须大于等于1，每页数量须为1～100", 422)
        with self.database.transaction() as connection:
            items = self.conference_repository.list_managed(connection, user_id, page_size, (page - 1) * page_size)
            total = self.conference_repository.count_managed(connection, user_id)
        return ConferenceListResponse(items=items, total=total, page=page, page_size=page_size)

    def create_conference(self, data: ConferenceCreate) -> int:
        """创建会议及管理员关联，事务提交后返回会议编号。

        调用入口负责检查平台管理权限，本方法处理创建业务。

        Args:
            data: 此次请求中待校验并处理的业务表单。

        Returns:
            所创建记录的内部编号。

        Raises:
            BusinessError: 会议至少需要一个管理员。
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

        账号不存在时抛出业务异常，由外层事务回滚。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            admin_ids: 需要加入指定会议管理名单的账号编号。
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

        未填写的时间暂时跳过，顺序不合法时抛出业务异常。

        Args:
            submission_opens_at: 开始接收论文登记的时间。
            abstract_due_at: 登记新论文及修改作者身份的截止时间。
            paper_due_at: 保存完整原稿及正文的截止时间。
            review_starts_at: 已发布审稿任务向审稿人开放的时间。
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
