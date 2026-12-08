"""管理员维护本会议专家的共享个人资料。"""

from typing import Literal

from fastapi import APIRouter, Depends, File, Header, Path, Request, Response, UploadFile
from psycopg2.extensions import connection as DatabaseConnection
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.auth.dependencies import (
    get_current_user,
    require_csrf,
    require_json_origin,
)
from app.modules.auth.types import SessionUser
from app.modules.files.routes import require_upload_origin
from app.modules.files.schemas import FileUploaded
from app.modules.files.service import FileService
from app.modules.papers.schemas import FileId
from app.modules.users.repository import UserRepository
from app.modules.users.schemas import ProfileResponse
from app.modules.users.service import ProfileService


class ExpertPersonalForm(BaseModel):
    """专家基本资料；邮箱、密码和评审容量由各自业务入口管理。"""

    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=100)
    gender: Literal['male', 'female', 'other', 'undisclosed'] | None = None
    institution: str | None = Field(default=None, max_length=200)
    department: str | None = Field(default=None, max_length=200)
    address: str | None = Field(default=None, max_length=500)
    postal_code: str | None = Field(default=None, max_length=20)
    homepage: str | None = Field(default=None, max_length=2048)
    biography: str | None = Field(default=None, max_length=5000)
    photo_file_id: FileId | None = None

    @field_validator(
        'institution',
        'department',
        'address',
        'postal_code',
        'homepage',
        'biography',
    )
    @classmethod
    def empty_to_none(cls, value: str | None) -> str | None:
        """可选文本留空时统一保存为空值。"""
        return value or None


class ExpertPersonalRepository:
    def can_manage(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        admin_id: int,
        expert_id: int,
    ) -> bool:
        """只有本会议管理员可以维护本会议嘉宾或审稿人，普通用户不在此范围。"""
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT 1
                FROM conference_admins a
                WHERE a.conference_id = %s
                  AND a.user_id = %s
                  AND (
                      EXISTS (
                          SELECT 1
                          FROM conference_guests g
                          WHERE g.conference_id = a.conference_id
                            AND g.user_id = %s
                      )
                      OR EXISTS (
                          SELECT 1
                          FROM conference_reviewers r
                          WHERE r.conference_id = a.conference_id
                            AND r.user_id = %s
                      )
                  )
                """,
                (conference_id, admin_id, expert_id, expert_id),
            )
            return cursor.fetchone() is not None

    def update(
        self,
        connection: DatabaseConnection,
        expert_id: int,
        form: ExpertPersonalForm,
    ) -> None:
        """只更新专家表单字段，保留账号凭据及未在此表单编辑的其他个人资料。"""
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE users
                SET name = %s,
                    gender = %s,
                    institution = %s,
                    department = %s,
                    address = %s,
                    postal_code = %s,
                    homepage = %s,
                    biography = %s,
                    photo_file_id = %s,
                    updated_at = clock_timestamp()
                WHERE id = %s
                """,
                (
                    form.name,
                    form.gender,
                    form.institution,
                    form.department,
                    form.address,
                    form.postal_code,
                    form.homepage,
                    form.biography,
                    form.photo_file_id,
                    expert_id,
                ),
            )


class ExpertPersonalService:
    def __init__(self, database: Database, files: FileService) -> None:
        self.database = database
        self.files = files
        self.repository = ExpertPersonalRepository()
        self.users = UserRepository()

    def check_access(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        admin_id: int,
        expert_id: int,
    ) -> None:
        """先锁会议再检查身份，避免移除专家身份与保存资料同时发生。"""
        with connection.cursor() as cursor:
            cursor.execute(
                'SELECT id FROM conferences WHERE id = %s FOR UPDATE',
                (conference_id,),
            )

        if not self.repository.can_manage(connection, conference_id, admin_id, expert_id):
            raise BusinessError('EXPERT_NOT_FOUND', '专家不存在或无管理权限', 404)

    def process(
        self,
        conference_id: int,
        admin_id: int,
        expert_id: int,
        form: ExpertPersonalForm | None = None,
        expected_etag: str | None = None,
    ) -> ProfileResponse:
        """读取或保存本会议专家（嘉宾/审稿人）的共享个人资料及照片关联。

        写入时按先会议后用户顺序加锁并比对共享资料版本，旧照片安排延迟清理。

        Args:
            conference_id: 目标会议编号。
            admin_id: 当前操作的会议管理员用户编号（新上传照片须归属该管理员）。
            expert_id: 目标专家的用户编号。
            form: 专家资料编辑表单；为 None 时仅读取。
            expected_etag: 写入时必传的个人资料乐观锁版本。

        Returns:
            专家最新共享资料 ProfileResponse。

        Raises:
            BusinessError: 非本会议专家或无管理权限(404)、版本冲突或照片被占用(409)时抛出。
        """
        with self.database.transaction() as connection:
            # 1. 锁定会议并校验管理员及专家身份
            self.check_access(connection, conference_id, admin_id, expert_id)

            # 2. 锁定专家用户行，防止与专家本人编辑个人资料并发覆盖
            current = self.users.find_by_id(connection, expert_id, for_update=True)
            assert current is not None

            if form is not None:
                # 3. 校验乐观锁版本（ETag）
                if expected_etag != f'"{current["updated_at"].isoformat()}"':
                    raise BusinessError(
                        'PROFILE_CONFLICT',
                        '专家资料已变化，请重新加载后修改',
                        409,
                    )

                # 规范化个人主页 URL
                cleaned_homepage = ProfileService(
                    self.database,
                    self.users,
                    self.files,
                ).clean_homepage(form.homepage)
                form = form.model_copy(update={'homepage': cleaned_homepage})

                # 4. 校验并绑定新照片，保存资料后对旧照片安排延迟清理
                previous = current['photo_file_id']
                photo_id = int(form.photo_file_id) if form.photo_file_id else None
                if photo_id is not None and photo_id != previous:
                    self.files.prepare_photo_link(connection, photo_id, admin_id)

                self.repository.update(connection, expert_id, form)
                if previous is not None and previous != photo_id:
                    self.files.repository.schedule_cleanup(connection, previous)

                # 重读最新资料以返回更新后的 updated_at
                current = self.users.find_by_id(connection, expert_id)
                assert current is not None

            return ProfileResponse.model_validate(
                {
                    **current,
                    'id': str(current['id']),
                    'photo_file_id': (
                        str(current['photo_file_id'])
                        if current['photo_file_id']
                        else None
                    ),
                }
            )


router = APIRouter(
    prefix='/api/manage/conferences/{conference_id}/experts',
    tags=['专家个人资料'],
)


def get_service(request: Request) -> ExpertPersonalService:
    """复用应用中的数据库和文件服务。"""
    files: FileService = request.app.state.file_service
    return ExpertPersonalService(files.database, files)


@router.get('/{expert_id}', response_model=ProfileResponse)
def get_profile(
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    expert_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ExpertPersonalService = Depends(get_service),
) -> ProfileResponse:
    """读取本会议专家资料，返回供保存时比对的版本。"""
    result = service.process(conference_id, user['id'], expert_id)
    response.headers['ETag'] = f'"{result.updated_at.isoformat()}"'
    response.headers['Cache-Control'] = 'no-store'
    return result


@router.put(
    '/{expert_id}',
    response_model=ProfileResponse,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def save_profile(
    data: ExpertPersonalForm,
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    expert_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: ExpertPersonalService = Depends(get_service),
) -> ProfileResponse:
    """管理员保存专家基本资料，If-Match使用读取时的个人资料版本。"""
    result = service.process(conference_id, user['id'], expert_id, data, expected_etag)
    response.headers['ETag'] = f'"{result.updated_at.isoformat()}"'
    response.headers['Cache-Control'] = 'no-store'
    return result


@router.post(
    '/{expert_id}/photo',
    response_model=FileUploaded,
    status_code=201,
    dependencies=[Depends(require_upload_origin), Depends(require_csrf)],
)
def upload_photo(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    expert_id: int = Path(ge=1, le=9223372036854775807),
    file: UploadFile = File(),
    user: SessionUser = Depends(get_current_user),
    service: ExpertPersonalService = Depends(get_service),
) -> FileUploaded:
    """检查会议及专家身份后上传照片；保存表单时再次校验权限并关联。"""
    with service.database.transaction() as connection:
        service.check_access(connection, conference_id, user['id'], expert_id)
    return service.files.upload_image(user['id'], file.filename, file.file)
