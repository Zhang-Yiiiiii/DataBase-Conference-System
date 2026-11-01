from pathlib import Path
import re


class LocalFileStorage:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def path(self, storage_key: str) -> Path:
        """根据服务器生成的存储标识定位文件，拒绝目录和用户提供的路径。"""
        if re.fullmatch(r"[0-9a-f]{32}\.(png|jpg|jpeg|pdf|doc|docx|zip|ppt|pptx)", storage_key) is None:
            raise ValueError("存储标识不合法")
        target = (self.root / storage_key).resolve()
        if target.parent != self.root:
            raise ValueError("文件路径超出存储目录")
        return target

    def write(self, storage_key: str, content: bytes) -> None:
        """将校验后的内容写入新文件，写入失败时删除本次不完整文件。"""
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
        """删除指定存储文件，文件已不存在时正常结束。"""
        self.path(storage_key).unlink(missing_ok=True)
