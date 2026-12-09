"""提供文件管理的本地存储操作。"""

from pathlib import Path
import re


class LocalFileStorage:
    """管理上传文件在本地磁盘的写入、读取和清理。

    Attributes:
        root: 业务文件或配置的本地根目录。
    """
    def __init__(self, root: Path) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            root: 业务文件或配置的本地根目录。
        """
        self.root = root.resolve()

    def path(self, storage_key: str) -> Path:
        """根据服务器生成的存储标识定位文件，拒绝目录和用户提供的路径。

        Args:
            storage_key: 文件在本地存储中的内部定位标识。

        Returns:
            指定存储标识在上传根目录下对应的绝对路径。

        Raises:
            ValueError: 存储标识不合法、文件路径超出存储目录。
        """
        if re.fullmatch(r"[0-9a-f]{32}\.(png|jpg|jpeg|pdf|doc|docx|zip|ppt|pptx)", storage_key) is None:
            raise ValueError("存储标识不合法")
        target = (self.root / storage_key).resolve()
        if target.parent != self.root:
            raise ValueError("文件路径超出存储目录")
        return target

    def write(self, storage_key: str, content: bytes) -> None:
        """将校验后的内容写入新文件，写入失败时删除本次不完整文件。

        Args:
            storage_key: 文件在本地存储中的内部定位标识。
            content: 用于存储或展示的当前内容。
        """
        self.root.mkdir(parents=True, exist_ok=True)
        target = self.path(storage_key)
        with target.open("xb") as stream:
            try:
                stream.write(content)
            except OSError:
                stream.close()
                target.unlink(missing_ok=True)
                raise

    def remove(self, storage_key: str) -> None:
        """删除指定存储文件，文件已不存在时正常结束。

        Args:
            storage_key: 文件在本地存储中的内部定位标识。
        """
        self.path(storage_key).unlink(missing_ok=True)
