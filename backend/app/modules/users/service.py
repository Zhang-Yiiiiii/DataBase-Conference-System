from app.core.database import Database
from app.modules.users.repository import UserRepository
from app.modules.users.types import ProfileData
from app.core.errors import BusinessError
from app.modules.users.schemas import ProfileUpdate, UserListResponse
from urllib.parse import urlsplit
from app.modules.files.service import FileService


class ProfileService:
    def __init__(self, database: Database, repository: UserRepository, files: FileService) -> None:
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

        keyword：搜索关键词，空字符串表示不限制关键词。
        page：页码，从1开始；page_size：每页数量，范围为1～100。
        平台管理员权限由调用此方法的路由检查。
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
        """清洗校验后在用户行锁内比对乐观锁版本，同事务更新文字资料与头像关联。

        Args:
            user_id: 当前登录用户编号。
            data: 本次提交的个人资料更新模型。
            expected_etag: 前端读取资料时取得的带双引号版本。

        Returns:
            更新后的完整个人资料字典（id 与 photo_file_id 转为字符串）。

        Raises:
            BusinessError: 字段长度或网址格式不合法(422)、用户不存在(404)、
                版本冲突或新照片已被占用(409)时抛出。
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
        """整理可选文本，空白内容统一保存为 None。

        value：输入内容；max_length：允许的字符数。
        label：报错时使用的字段名称；error_code：对应的业务错误码。
        返回去除首尾空白后的内容，超过长度时抛出异常。
        """
        if value is None:
            return None
        value = value.strip()
        if len(value) > max_length:
            raise BusinessError(error_code, f"{label}长度不能超过{max_length}个字符")
        return value or None

    def clean_homepage(self, value: str | None) -> str | None:
        """检查 value 是否为完整的 HTTP 或 HTTPS 个人主页地址。

        返回去除首尾空白的网址，未填写时返回 None，格式不合法时抛出异常。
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
