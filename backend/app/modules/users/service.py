"""提供个人资料管理的业务操作。"""

from app.core.database import Database
from app.modules.users.repository import UserRepository
from app.modules.users.types import ProfileData
from app.core.errors import BusinessError
from app.modules.users.schemas import ProfileUpdate, UserListResponse
from urllib.parse import urlsplit
from app.modules.files.service import FileService


class ProfileService:
    """处理个人资料管理的业务操作。

    Attributes:
        database: 提供应用数据库连接和事务的对象。
        repository: 负责当前模块与数据库读写的业务仓储。
        files: 提供上传文件校验、访问和清理安排的业务服务。
    """
    def __init__(self, database: Database, repository: UserRepository, files: FileService) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            database: 提供应用数据库连接和事务的对象。
            repository: 负责当前模块与数据库读写的业务仓储。
            files: 提供上传文件校验、访问和清理安排的业务服务。
        """
        self.database = database
        self.repository = repository
        self.files = files

    def search_users(
        self,
        keyword: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> UserListResponse:
        """按姓名或邮箱查询用户，返回当前页及匹配总人数。

        平台管理员权限由调用此方法的路由检查。

        Args:
            keyword: 用于筛选业务记录的搜索词。
            page: 从 1 开始的页码。
            page_size: 每页最多返回的记录数。

        Returns:
            当前页记录、匹配总数和分页信息。

        Raises:
            BusinessError: 页码必须大于等于1，每页数量须为1～100。
        """
        if page < 1 or not 1 <= page_size <= 100:
            raise BusinessError(
                "INVALID_PAGINATION",
                "页码必须大于等于1，每页数量须为1～100",
                422,
            )

        keyword = keyword.strip()
        offset = (page - 1) * page_size

        # 列表和总人数使用相同的搜索关键词
        with self.database.transaction() as connection:
            items = self.repository.search(
                connection, keyword, limit=page_size, offset=offset,
            )
            total = self.repository.count(connection, keyword)

        return UserListResponse(
            items=items, total=total, page=page, page_size=page_size,
        )

    def get_profile(self, user_id: int) -> ProfileData:
        """读取 user_id 对应的个人资料，未找到时抛出异常。

        返回给前端的用户编号和照片文件编号使用字符串。

        Args:
            user_id: 目标用户账号的编号。

        Returns:
            当前账号可以查看的个人资料和照片引用。

        Raises:
            BusinessError: 用户不存在。
        """
        with self.database.transaction() as connection:
            user = self.repository.find_by_id(connection, user_id)
        if user is None:
            raise BusinessError("USER_NOT_FOUND", "用户不存在", 404)
        return {
            **user,
            "id": str(user["id"]),
            "photo_file_id": str(user["photo_file_id"]) if user["photo_file_id"] is not None else None,
        }

    def update_profile(
        self,
        user_id: int,
        data: ProfileUpdate,
        expected_etag: str,
    ) -> ProfileData:
        """当前登录用户修改共享个人资料并更新头像。

        新头像须属于当前用户且可用于个人资料，替换头像时安排清理旧图。

        Args:
            user_id: 当前登录用户编号。
            data: 本次提交的个人资料更新模型。
            expected_etag: 前端读取资料时取得的带双引号版本。

        Returns:
            更新后的完整个人资料字典（id 与 photo_file_id 转为字符串）。

        Raises:
            BusinessError: 名字长度不合法、电话长度不合法、用户不存在。
        """
        name = data.name.strip()
        phone = data.phone.strip()

        if len(name) < 1 or len(name) > 100:
            raise BusinessError("NAME_NOT_VALID", "名字长度不合法")
        if len(phone) < 1 or len(phone) > 32:
            raise BusinessError("PHONE_NOT_VALID", "电话长度不合法")

        # 事务外完成纯内存字段清洗，缩短数据库持锁时间
        cleaned_data = data.model_copy(
            update={
                "name": name,
                "phone": phone,
                "education": self.clean_optional_text(data.education, 100, "学历", "EDUCATION_NOT_VALID"),
                "professional_title": self.clean_optional_text(data.professional_title, 100, "职称", "TITLE_NOT_VALID"),
                "institution": self.clean_optional_text(data.institution, 200, "工作单位", "INSTITUTION_NOT_VALID"),
                "department": self.clean_optional_text(data.department, 200, "二级单位", "DEPARTMENT_NOT_VALID"),
                "postal_code": self.clean_optional_text(data.postal_code, 20, "邮编", "POSTAL_CODE_NOT_VALID"),
                "address": self.clean_optional_text(data.address, 500, "通讯地址", "ADDRESS_NOT_VALID"),
                "homepage": self.clean_homepage(data.homepage),
                "biography": self.clean_optional_text(data.biography, 5000, "个人简介", "BIOGRAPHY_NOT_VALID"),
            }
        )
        
        
        with self.database.transaction() as connection:
            user = self.repository.find_by_id(connection, user_id, for_update=True) # 加锁查询
            if user is None:
                raise BusinessError("USER_NOT_FOUND", "用户不存在", 404)
            # 锁定后再比对版本，避免旧页面覆盖其他页面刚保存的资料
            if expected_etag != '"' + user["updated_at"].isoformat() + '"':
                raise BusinessError("PROFILE_CONFLICT", "个人资料已被修改，请刷新页面后重试", 409)
            previous_id = user['photo_file_id']
            # 省略字段保留照片，显式传None移除照片
            if 'photo_file_id' not in data.model_fields_set:
                cleaned_data = cleaned_data.model_copy(update={'photo_file_id': str(previous_id) if previous_id is not None else None})
            photo_id = int(cleaned_data.photo_file_id) if cleaned_data.photo_file_id else None
            if photo_id is not None and photo_id != previous_id:
                self.files.prepare_photo_link(connection, photo_id, user_id)
                
            self.repository.update_profile(connection, user_id, cleaned_data)
            # 旧头像被替换或移除时安排延迟清理，避免事务回滚误删磁盘文件
            if previous_id is not None and previous_id != photo_id:
                self.files.repository.schedule_cleanup(connection, previous_id)
            user = self.repository.find_by_id(connection, user_id)
            if user is None:
                raise BusinessError("USER_NOT_FOUND", "用户不存在", 404)
        return {
            **user,
            "id": str(user["id"]),
            "photo_file_id": str(user["photo_file_id"]) if user["photo_file_id"] is not None else None,
        }

    @staticmethod
    def clean_optional_text(
        value: str | None, max_length: int, label: str, error_code: str
    ) -> str | None:
        """整理可选文本并检查指定字段的字符长度。

        Args:
            value: 待校验或清洗的输入值。
            max_length: 该字段允许保存的字符数上限。
            label: 用于向用户说明当前事件的文字。
            error_code: 文本内容不合法时返回的业务错误码。

        Returns:
            去除首尾空白后的字符串，输入为空白或未填写时返回 None。
        """
        if value is None:
            return None
        value = value.strip()
        if len(value) > max_length:
            raise BusinessError(error_code, f"{label}长度不能超过{max_length}个字符")
        return value or None

    def clean_homepage(self, value: str | None) -> str | None:
        """校验可选个人主页地址的协议和网址格式。

        Args:
            value: 待校验或清洗的输入值。

        Returns:
            去除首尾空白并通过检查的网址。未填写时返回 None。

        Raises:
            BusinessError: 个人主页请填写完整的http或https网址。
        """
        value = self.clean_optional_text(value, 2048, "个人主页", "HOMEPAGE_NOT_VALID")
        if value is None:
            return None
        try:
            parts = urlsplit(value)
            valid = (
                parts.scheme in ("http", "https")
                and bool(parts.hostname)
                and parts.username is None
                and parts.password is None
                and not any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in value)
                and "\\" not in value
            )
            # 读取端口时同时检查格式和范围
            parts.port
        except ValueError:
            valid = False
        if not valid:
            raise BusinessError("HOMEPAGE_NOT_VALID", "个人主页请填写完整的http或https网址")
        return value
