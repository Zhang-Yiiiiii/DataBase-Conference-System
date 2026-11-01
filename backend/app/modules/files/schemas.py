from pydantic import BaseModel
from datetime import datetime


class FileRecord(BaseModel):
    """服务内部使用的文件记录，存储标识不返回给前端。"""

    id: int
    original_name: str
    storage_key: str
    file_type: str
    size_bytes: int
    uploaded_by: int
    cleanup_after: datetime | None


class FileUploaded(BaseModel):
    """上传成功后返回文件编号和基本信息，供表单保存关联。"""

    id: str
    original_name: str
    file_type: str
    size_bytes: int
