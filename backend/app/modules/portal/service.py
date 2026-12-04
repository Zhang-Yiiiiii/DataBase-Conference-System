from psycopg2.extensions import connection as DatabaseConnection

from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.conferences.service import ConferenceService
from app.modules.conferences.schemas import ConferenceTimeline, REQUIRED_CONFERENCE_CONTENT
from app.modules.portal.repository import PortalRepository
from app.modules.files.service import FileService
from app.modules.portal.schemas import (
    OrganizationInput, OrganizationList, PublicationStatus, PublicConference, PublicConferenceList,
)


class PortalService:
    def __init__(self, database: Database, repository: PortalRepository, conferences: ConferenceService, files: FileService) -> None:
        self.database = database
        self.repository = repository
        self.conferences = conferences
        self.files = files

    def load_managed(
        self, connection: DatabaseConnection, conference_id: int, user_id: int,
        expected_etag: str | None = None,
    ) -> ConferenceTimeline:
        """检查会议权限并读取版本，写操作传expected_etag时锁定会议并比较版本。

        connection：当前事务；conference_id：目标会议；user_id：会话用户。
        返回的会议记录供同一事务内的发布或单位修改使用。
        """
        self.conferences.require_admin(connection, conference_id, user_id)
        current = self.conferences.conference_repository.get_timeline(connection, conference_id, for_update=expected_etag is not None)
        if current is None:
            raise BusinessError("CONFERENCE_NOT_FOUND", "会议不存在", 404)
        if expected_etag is not None and expected_etag != f'"{current.updated_at.isoformat()}"':
            raise BusinessError("CONFERENCE_CONFLICT", "会议资料已被修改，请重新加载", 409)
        return current

    def get_organizations(self, conference_id: int, user_id: int) -> OrganizationList:
        """检查当前用户管理权限后返回单位列表及会议版本。"""
        with self.database.transaction() as connection:
            current = self.load_managed(connection, conference_id, user_id)
            return OrganizationList(items=self.repository.list_organizations(connection, conference_id), updated_at=current.updated_at)

    def save_organization(
        self, conference_id: int, user_id: int, data: OrganizationInput,
        expected_etag: str, organization_id: int | None = None,
    ) -> OrganizationList:
        """在会议行锁内新增或修改组织单位，并同步处理 Logo 文件关联与旧图清理。

        Args:
            conference_id: 目标会议编号。
            user_id: 当前操作的会议管理员用户编号。
            data: 单位资料与可选 Logo 文件编号表单。
            expected_etag: 页面加载时取得的会议乐观锁版本。
            organization_id: 修改已有单位时传入编号；新增时传 None。

        Returns:
            更新后的完整单位列表及最新会议 updated_at 版本。

        Raises:
            BusinessError: 无权限(403)、单位不存在(404)、版本冲突或文件占用(409)、
                已发布会议移除最后一个主办单位(422)时抛出。
        """
        with self.database.transaction() as connection:
            current = self.load_managed(connection, conference_id, user_id, expected_etag)
            previous_id: int | None = None
            if organization_id is not None:
                previous = next((item for item in self.repository.list_organizations(connection, conference_id)
                                 if item.id == str(organization_id)), None)
                if previous is None:
                    raise BusinessError("ORGANIZATION_NOT_FOUND", "该会议中不存在此单位", 404)
                previous_id = int(previous.logo_file_id) if previous.logo_file_id else None
                # 旧客户端省略Logo字段时保留原图，显式传None表示移除
                if "logo_file_id" not in data.model_fields_set:
                    data = data.model_copy(update={"logo_file_id": previous.logo_file_id})
            logo_id = int(data.logo_file_id) if data.logo_file_id else None
            if logo_id is not None:
                self.files.prepare_logo_link(connection, logo_id, user_id, organization_id, previous_id)
            if organization_id is None:
                self.repository.create_organization(connection, conference_id, data)
            elif not self.repository.update_organization(connection, conference_id, organization_id, data):
                raise BusinessError("ORGANIZATION_NOT_FOUND", "该会议中不存在此单位", 404)
            # 替换或移除 Logo 时安排旧文件延迟清理，防止事务回滚误删
            if previous_id is not None and previous_id != logo_id:
                self.files.repository.schedule_cleanup(connection, previous_id)
            return self.finish_organization_change(connection, conference_id, current)

    def delete_organization(self, conference_id: int, user_id: int, organization_id: int, expected_etag: str) -> OrganizationList:
        """删除本会议的单位展示，检查失败时事务回滚。

        conference_id和organization_id共同限定范围，user_id为会话用户，expected_etag为旧版本。
        """
        with self.database.transaction() as connection:
            current = self.load_managed(connection, conference_id, user_id, expected_etag)
            previous = next((item for item in self.repository.list_organizations(connection, conference_id)
                             if item.id == str(organization_id)), None)
            if not self.repository.delete_organization(connection, conference_id, organization_id):
                raise BusinessError("ORGANIZATION_NOT_FOUND", "该会议中不存在此单位", 404)
            if previous is not None and previous.logo_file_id:
                self.files.repository.schedule_cleanup(connection, int(previous.logo_file_id))
            return self.finish_organization_change(connection, conference_id, current)

    def finish_organization_change(self, connection: DatabaseConnection, conference_id: int, current: ConferenceTimeline) -> OrganizationList:
        """检查公开会议仍有主办单位，再更新版本并返回列表。

        connection保持调用方事务，current为修改前锁定的会议记录。
        """
        items = self.repository.list_organizations(connection, conference_id)
        if current.is_published and not any(item.organization_type == "host" for item in items):
            raise BusinessError("HOST_REQUIRED", "已发布会议至少保留一个主办单位", 422)
        self.repository.touch_conference(connection, conference_id)
        latest = self.conferences.conference_repository.get_timeline(connection, conference_id)
        assert latest is not None
        return OrganizationList(items=items, updated_at=latest.updated_at)

    def publication_status(self, connection: DatabaseConnection, conference_id: int, current: ConferenceTimeline) -> PublicationStatus:
        """整理发布前缺失项，current为本事务读取的会议，connection用于读取内容及单位。"""
        details = self.conferences.conference_repository.find_by_id(connection, conference_id)
        assert details is not None
        missing = [label for field, label in REQUIRED_CONFERENCE_CONTENT if not getattr(details, field)]
        dates = [
            ("投稿开始", current.submission_opens_at), ("摘要截止", current.abstract_due_at),
            ("正文截止", current.paper_due_at), ("评审开始", current.review_starts_at),
            ("初审截止", current.initial_review_due_at), ("rebuttal开始", current.rebuttal_starts_at),
            ("rebuttal截止", current.rebuttal_due_at), ("复评截止", current.reassessment_due_at),
            ("结果发布时间", current.decision_publish_at), ("定稿截止", current.final_due_at),
            ("报名开始", current.registration_opens_at), ("报名截止", current.registration_due_at),
            ("会议开始", current.starts_at), ("会议结束", current.ends_at),
        ]
        missing.extend(label for label, value in dates if value is None)
        if not any(item.organization_type == "host" for item in self.repository.list_organizations(connection, conference_id)):
            missing.append("主办单位")
        return PublicationStatus(id=current.id, name=current.name, is_published=current.is_published,
                                 published_at=current.published_at, updated_at=current.updated_at, missing_fields=missing)

    def get_publication(self, conference_id: int, user_id: int) -> PublicationStatus:
        """返回当前用户所管理会议的发布状态和待补充内容。"""
        with self.database.transaction() as connection:
            current = self.load_managed(connection, conference_id, user_id)
            return self.publication_status(connection, conference_id, current)

    def set_publication(self, conference_id: int, user_id: int, is_published: bool, expected_etag: str) -> PublicationStatus:
        """发布或下架会议，保留首次发布时间和已有业务记录。

        is_published是目标状态，expected_etag是加载时版本；conference_id和user_id限定权限。
        发布前检查完整内容及时间顺序，下架只修改公开状态。
        """
        with self.database.transaction() as connection:
            current = self.load_managed(connection, conference_id, user_id, expected_etag)
            status = self.publication_status(connection, conference_id, current)
            if is_published:
                if status.missing_fields:
                    raise BusinessError("CONFERENCE_INCOMPLETE", "发布前请补充：" + "、".join(status.missing_fields), 422)
                self.conferences.validate_timeline(current)
            if current.is_published != is_published:
                self.repository.set_publication(connection, conference_id, is_published)
                latest = self.conferences.conference_repository.get_timeline(connection, conference_id)
                assert latest is not None
                current = latest
            return self.publication_status(connection, conference_id, current)

    def list_public(self, page: int, page_size: int) -> PublicConferenceList:
        """返回已发布会议，page从1开始，page_size范围1～100。"""
        if page < 1 or not 1 <= page_size <= 100:
            raise BusinessError("INVALID_PAGINATION", "分页参数不合法", 422)
        with self.database.transaction() as connection:
            items = self.repository.list_public(connection, page_size, (page - 1) * page_size)
            total = self.repository.count_public(connection)
        return PublicConferenceList(items=items, total=total, page=page, page_size=page_size)

    def get_public(self, conference_id: int) -> PublicConference:
        """访客读取公开会议资料，未发布与不存在统一返回404。"""
        with self.database.transaction() as connection:
            result = self.repository.get_public(connection, conference_id)
            if result is None:
                raise BusinessError("CONFERENCE_NOT_FOUND", "会议不存在或尚未公开", 404)
            result.organizations = self.repository.list_organizations(connection, conference_id)
            return result
