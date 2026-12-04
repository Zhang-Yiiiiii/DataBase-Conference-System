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
    def __init__(self, database: Database, repository: ReviewerRepository,
                 conferences: ConferenceService, auth: AuthService) -> None:
        self.database = database
        self.repository = repository
        self.conferences = conferences
        self.auth = auth

    @staticmethod
    def profile_etag(conference_id: int, user_id: int, data: ReviewerProfile) -> str:
        """按身份、容量及关键词生成内容版本；任务数变化通过保存时重新检查处理。"""
        content = [conference_id, user_id, data.review_capacity, [item.model_dump() for item in data.keywords]]
        return '"' + hashlib.sha256(json.dumps(content, ensure_ascii=False, sort_keys=True).encode()).hexdigest() + '"'

    def profile(self, conference_id: int, user_id: int, operator_id: int | None = None) -> ReviewerProfile:
        """读取本人资料；管理端传operator_id，先检查其会议管理权限。"""
        with self.database.transaction() as connection:
            if operator_id is not None:
                self.conferences.require_admin(connection, conference_id, operator_id)
            result = self.repository.profile(connection, conference_id, user_id)
            if result is None:
                raise BusinessError('REVIEWER_NOT_FOUND', '没有该会议的审稿身份', 404)
            return result

    def update_profile(self, conference_id: int, user_id: int, data: ReviewerProfileUpdate, expected_etag: str, operator_id: int | None = None) -> ReviewerProfile:
        """保存审稿人的会议领域关键词与评审容量（按先会议后身份顺序加锁）。

        未发布草案同样占用容量，撤稿、删除和退出论文不占容量；任一步失败整体回滚。

        Args:
            conference_id: 目标会议编号。
            user_id: 目标审稿人用户编号。
            data: 完整的容量与关键词更新表单。
            expected_etag: 页面加载时取得的乐观锁版本。
            operator_id: 本人操作传 None；会议管理员代为修改时传入管理员编号。

        Returns:
            更新后的最新审稿人会议资料 ReviewerProfile。

        Raises:
            BusinessError: 无管理权限(403)、无该会议审稿身份(404)、版本冲突或容量低于已占用数(409)时抛出。
        """
        with self.database.transaction() as connection:
            # 先锁会议再查/改审稿身份，与自动分配保持一致的锁顺序防死锁
            self.conferences.conference_repository.get_timeline(connection, conference_id, for_update=True)
            if operator_id is not None:
                self.conferences.require_admin(connection,conference_id,operator_id)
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
        """分页列出本人审稿会议，为填写会议资料提供入口。"""
        if page < 1 or not 1 <= page_size <= 100:
            raise BusinessError('INVALID_PAGINATION', '分页参数不合法', 422)
        with self.database.transaction() as connection:
            items, total = self.repository.own_conferences(connection, user_id, page_size, (page-1)*page_size)
        return ReviewerConferenceList(items=items, total=total, page=page, page_size=page_size)

    def add(self, conference_id: int, operator_id: int, data: ReviewerCreate) -> ReviewerAdded:
        """为会议添加审稿人：新邮箱同事务开户并入队初始密码邮件，已有邮箱复用原账号与资料。

        若不同会议并发为同一新邮箱开户触发唯一约束冲突，会自动重试一次复用已建账号。

        Args:
            conference_id: 目标会议编号。
            operator_id: 当前操作的会议管理员用户编号。
            data: 审稿人表单（批量导入时为含容量与关键词的 ReviewerImportData）。

        Returns:
            包含审稿人信息及 account_created/membership_created 标记的 ReviewerAdded。

        Raises:
            BusinessError: 无管理权限(403)或重试后仍发生并发冲突(409)时抛出。
        """
        for attempt in range(2):
            try:
                with self.database.transaction() as connection:
                    self.conferences.require_admin(connection, conference_id, operator_id)
                    self.conferences.conference_repository.get_timeline(connection, conference_id, for_update=True)
                    user = self.auth.repository.find_by_email(connection, str(data.email))
                    created = user is None
                    if user is None:
                        # 新邮箱：创建账号、写入基础资料并同事务入队 24 小时初始密码邮件
                        password = self.auth.passwords.generate_initial_password()
                        now = self.database.now(connection)
                        expires = now + timedelta(hours=24)
                        user_id = self.auth.repository.create_user(connection, str(data.email), self.auth.passwords.hash(password), expires)
                        self.repository.initialize_profile(connection, user_id, data)
                        self.auth.notifications.enqueue_initial_password(connection, user_id, str(data.email), password, now, expires)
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
        """检查会议管理权限后分页查询；页码从1开始。"""
        if page < 1 or not 1 <= page_size <= 100:
            raise BusinessError('INVALID_PAGINATION', '分页参数不合法', 422)
        with self.database.transaction() as connection:
            self.conferences.require_admin(connection, conference_id, operator_id)
            items, total = self.repository.list_page(connection, conference_id, page_size, (page - 1) * page_size)
        return ReviewerList(items=items, total=total, page=page, page_size=page_size)
