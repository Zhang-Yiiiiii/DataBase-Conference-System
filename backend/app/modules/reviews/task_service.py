"""提供论文评审的业务操作。"""

from pathlib import Path
from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.files.service import FileService
from app.modules.reviews.task_repository import ReviewTaskRepository
from app.modules.reviews.task_schemas import ReviewTaskPage, ReviewPaper, ReviewFile


class ReviewTaskService:
    """处理论文评审的业务操作。

    Attributes:
        database: 提供应用数据库连接和事务的对象。
        repository: 负责当前模块与数据库读写的业务仓储。
        files: 提供上传文件校验、访问和清理安排的业务服务。
    """
    def __init__(self, database: Database, repository: ReviewTaskRepository, files: FileService) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            database: 提供应用数据库连接和事务的对象。
            repository: 负责当前模块与数据库读写的业务仓储。
            files: 提供上传文件校验、访问和清理安排的业务服务。
        """
        self.database = database
        self.repository = repository
        self.files = files

    def list_tasks(self, user_id: int, page: int, page_size: int) -> ReviewTaskPage:
        """返回会话用户的任务分页，不接受前端指定其他审稿人。

        Args:
            user_id: 目标用户账号的编号。
            page: 从 1 开始的页码。
            page_size: 每页最多返回的记录数。

        Returns:
            当前页可查看的审稿任务及匹配总数。
        """
        with self.database.transaction() as connection:
            return self.repository.list_tasks(connection, user_id, page, page_size)

    def paper(self, user_id: int, task_id: int) -> ReviewPaper:
        """按当前时间和任务归属检查权限，返回匿名论文资料。

        Args:
            user_id: 目标用户账号的编号。
            task_id: 目标审稿任务的编号。

        Returns:
            本人评审任务中的匿名稿件、论文信息及文件列表。

        Raises:
            BusinessError: 评审任务未开放或已停止。
        """
        with self.database.transaction() as connection:
            paper = self.repository.paper(connection, user_id, task_id)
            if paper is None:
                raise BusinessError('REVIEW_TASK_UNAVAILABLE', '评审任务未开放或已停止', 404)
            return paper

    def file(self, user_id: int, task_id: int, file_id: int) -> tuple[ReviewFile, Path]:
        """检查文件属于本人开放任务，再复用文件服务读取磁盘内容。

        返回匿名文件信息和磁盘路径，路由据此处理预览及下载。

        Args:
            user_id: 目标用户账号的编号。
            task_id: 目标审稿任务的编号。
            file_id: 关联的上传文件编号。

        Returns:
            二元组，依次为审稿人可见的匿名文件信息及文件的本地路径。

        Raises:
            BusinessError: 文件不存在或无权访问。
        """
        paper = self.paper(user_id, task_id)
        item = next((item for item in [paper.body, *paper.attachments] if item.id == str(file_id)), None)
        if item is None:
            raise BusinessError('FILE_NOT_FOUND', '文件不存在或无权访问', 404)
        _, path = self.files.get_content(file_id, user_id)
        return item, path
