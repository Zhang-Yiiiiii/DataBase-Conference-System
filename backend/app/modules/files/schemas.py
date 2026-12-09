"""提供文件管理的请求和响应模型。"""

from pydantic import BaseModel
from datetime import datetime


class FileRecord(BaseModel):
    """服务内部使用的文件记录，存储标识不返回给前端。

    Attributes:
        id: 记录的唯一编号。
        original_name: 文件上传时使用的原始文件名。
        storage_key: 文件在本地存储中的内部定位标识。
        file_type: 经过校验的实际文件类型。
        size_bytes: 文件长度，以字节为单位。
        uploaded_by: 上传文件的用户账号编号。
        cleanup_after: 文件进入后台清理范围的时间。
    """

    id: int
    original_name: str
    storage_key: str
    file_type: str
    size_bytes: int
    uploaded_by: int
    cleanup_after: datetime | None


class FileUploaded(BaseModel):
    """上传成功后返回文件编号和基本信息，供表单保存关联。

    Attributes:
        id: 记录的唯一编号。
        original_name: 文件上传时使用的原始文件名。
        file_type: 经过校验的实际文件类型。
        size_bytes: 文件长度，以字节为单位。
    """

    id: str
    original_name: str
    file_type: str
    size_bytes: int
