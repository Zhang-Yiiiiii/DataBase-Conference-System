"""提供会议专家管理的业务操作。"""

from datetime import timedelta
import hashlib
import json

from psycopg2.errors import UniqueViolation

from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.auth.service import AuthService
from app.modules.conferences.service import ConferenceService
from app.modules.reviewers.repository import ReviewerRepository
from app.modules.reviewers.schemas import ReviewerCreate, ReviewerAdded, ReviewerList
from app.modules.reviewers.schemas import ReviewerProfileUpdate, ReviewerProfile, ReviewerConferenceList
from app.modules.reviewers.schemas import ReviewerImportData


class ReviewerService:
    """处理会议专家管理的业务操作。

    Attributes:
        database: 提供应用数据库连接和事务的对象。
        repository: 负责当前模块与数据库读写的业务仓储。
        conferences: 供当前业务查询会议配置及管理身份的依赖。
        auth: 负责账号认证和新专家开户的服务。
    """
    def __init__(self, database: Database, repository: ReviewerRepository,
                 conferences: ConferenceService, auth: AuthService) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            database: 提供应用数据库连接和事务的对象。
            repository: 负责当前模块与数据库读写的业务仓储。
            conferences: 供当前业务查询会议配置及管理身份的依赖。
            auth: 负责账号认证和新专家开户的服务。
        """
        self.database = database
        self.repository = repository
        self.conferences = conferences
        self.auth = auth

    @staticmethod
    def profile_etag(conference_id: int, user_id: int, data: ReviewerProfile) -> str:
        """按身份、容量及关键词生成内容版本；任务数变化通过保存时重新检查处理。

        Args:
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
            data: 此次请求中待校验并处理的业务表单。

        Returns:
            经过本次处理得到的文本值。
        """
        content = [conference_id, user_id, data.review_capacity, [item.model_dump() for item in data.keywords]]
        return '"' + hashlib.sha256(json.dumps(content, ensure_ascii=False, sort_keys=True).encode()).hexdigest() + '"'

    def profile(self, conference_id: int, user_id: int, operator_id: int | None = None) -> ReviewerProfile:
        """查看审稿人在指定会议的审稿容量及领域关键词。

        operator_id 为 None 时本人查看，传入用户编号时按会议管理员权限查看。

        Args:
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
            operator_id: 为 None 时由本人查看，传入编号时按会议管理员权限查询。

        Returns:
            该审稿人在指定会议的领域关键词、容量与已占用任务数。

        Raises:
            BusinessError: 没有该会议的审稿身份。
        """
        with self.database.transaction() as connection:
            if operator_id is not None:
                self.conferences.require_admin(connection, conference_id, operator_id)
            result = self.repository.profile(connection, conference_id, user_id)
            if result is None:
                raise BusinessError('REVIEWER_NOT_FOUND', '没有该会议的审稿身份', 404)
            return result

    def update_profile(self, conference_id: int, user_id: int, data: ReviewerProfileUpdate, expected_etag: str, operator_id: int | None = None) -> ReviewerProfile:
        """保存审稿人在指定会议的容量和评审领域。

        operator_id 为 None 时由本人编辑，传入用户编号时由会议管理员代改。容量不得低于实际占用数，待发布草案也计入占用。

        Args:
            conference_id: 目标会议编号。
            user_id: 目标审稿人用户编号。
            data: 完整的容量与关键词更新表单。
            expected_etag: 页面加载时取得的乐观锁版本。
            operator_id: 为 None 时由本人编辑，传入编号时按会议管理员权限代改。

        Returns:
            更新后的最新审稿人会议资料 ReviewerProfile。

        Raises:
            BusinessError: 没有该会议的审稿身份、会议资料已修改，请重新加载后再保存。
        """
        with self.database.transaction() as connection:
            # 先锁会议再查/改审稿身份，与自动分配保持一致的锁顺序防死锁
            self.conferences.conference_repository.get_timeline(connection, conference_id, for_update=True)
            if operator_id is not None:
                self.conferences.require_admin(connection, conference_id, operator_id)
            current = self.repository.profile(connection, conference_id, user_id)
            if current is None:
                raise BusinessError('REVIEWER_NOT_FOUND', '没有该会议的审稿身份', 404)
            if self.profile_etag(conference_id, user_id, current) != expected_etag:
                raise BusinessError('REVIEWER_CONFLICT', '会议资料已修改，请重新加载后再保存', 409)
            if data.review_capacity < current.assigned_count:
                raise BusinessError('CAPACITY_TOO_SMALL', f'容量不能低于已占用的{current.assigned_count}篇论文', 409)
            self.repository.update_profile(connection, conference_id, user_id, data)
            result = self.repository.profile(connection, conference_id, user_id)
            assert result is not None
            return result

    def own_conferences(self, user_id: int, page: int, page_size: int) -> ReviewerConferenceList:
        """分页列出本人审稿会议，为填写会议资料提供入口。

        Args:
            user_id: 目标用户账号的编号。
            page: 从 1 开始的页码。
            page_size: 每页最多返回的记录数。

        Returns:
            当前页记录、匹配总数和分页信息。

        Raises:
            BusinessError: 分页参数不合法。
        """
        if page < 1 or not 1 <= page_size <= 100:
            raise BusinessError('INVALID_PAGINATION', '分页参数不合法', 422)
        with self.database.transaction() as connection:
            items, total = self.repository.own_conferences(connection, user_id, page_size, (page-1)*page_size)
        return ReviewerConferenceList(items=items, total=total, page=page, page_size=page_size)

    def add(self, conference_id: int, operator_id: int, data: ReviewerCreate) -> ReviewerAdded:
        """会议管理员按邮箱添加审稿人并设置会议身份。

        已有邮箱沿用原账号和资料。新邮箱开户并安排发送初始密码邮件。

        Args:
            conference_id: 目标会议编号。
            operator_id: 当前操作的会议管理员用户编号。
            data: 审稿人表单（批量导入时为含容量与关键词的 ReviewerImportData）。

        Returns:
            包含审稿人信息及 account_created/membership_created 标记的 ReviewerAdded。

        Raises:
            BusinessError: 账号或会议身份已发生变化，请刷新后重试。
            AssertionError: 添加审稿人未返回结果。
        """
        for attempt in range(2):
            try:
                with self.database.transaction() as connection:
                    self.conferences.require_admin(connection, conference_id, operator_id)
                    self.conferences.conference_repository.get_timeline(connection, conference_id, for_update=True)
                    user = self.auth.repository.find_by_email(connection, str(data.email))
                    created = user is None
                    if user is None:
                        # 新邮箱：创建账号、写入基础资料并在提交后发送 24 小时初始密码邮件
                        password = self.auth.passwords.generate_initial_password()
                        now = self.database.now(connection)
                        expires = now + timedelta(hours=24)
                        user_id = self.auth.repository.create_user(connection, str(data.email), self.auth.passwords.hash(password), expires)
                        self.repository.initialize_profile(connection, user_id, data)
                        self.auth.repository.record_password_request(connection, user_id)
                        self.auth.notifications.enqueue_initial_password(connection, str(data.email), password, now, expires)
                    else:
                        user_id = user['id']
                    # 同一会议重复添加时直接返回现有身份，不重复发信
                    existing = self.repository.find(connection, conference_id, user_id)
                    if existing is not None:
                        return ReviewerAdded(reviewer=existing, account_created=False, membership_created=False)
                    self.repository.add(connection, conference_id, user_id)
                    if isinstance(data, ReviewerImportData):
                        self.repository.update_profile(connection, conference_id, user_id,
                                                       ReviewerProfileUpdate(review_capacity=data.review_capacity, keywords=data.keywords))
                    reviewer = self.repository.find(connection, conference_id, user_id)
                    assert reviewer is not None
                    return ReviewerAdded(reviewer=reviewer, account_created=created, membership_created=True)
            except UniqueViolation:
                if attempt:
                    raise BusinessError('REVIEWER_CONFLICT', '账号或会议身份已发生变化，请刷新后重试', 409) from None
        raise AssertionError('添加审稿人未返回结果')

    def list_page(self, conference_id: int, operator_id: int, page: int, page_size: int) -> ReviewerList:
        """检查会议管理权限后分页查询；页码从 1 开始。

        Args:
            conference_id: 目标会议的编号。
            operator_id: 执行本次操作的登录用户编号。
            page: 从 1 开始的页码。
            page_size: 每页最多返回的记录数。

        Returns:
            当前页记录、匹配总数和分页信息。

        Raises:
            BusinessError: 分页参数不合法。
        """
        if page < 1 or not 1 <= page_size <= 100:
            raise BusinessError('INVALID_PAGINATION', '分页参数不合法', 422)
        with self.database.transaction() as connection:
            self.conferences.require_admin(connection, conference_id, operator_id)
            items, total = self.repository.list_page(connection, conference_id, page_size, (page - 1) * page_size)
        return ReviewerList(items=items, total=total, page=page, page_size=page_size)
