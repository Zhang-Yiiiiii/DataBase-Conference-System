from pathlib import Path
from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.files.service import FileService
from app.modules.reviews.repository import ReviewTaskRepository
from app.modules.reviews.schemas import ReviewTaskPage, ReviewPaper, ReviewFile


class ReviewTaskService:
    def __init__(self, database: Database, repository: ReviewTaskRepository, files: FileService) -> None:
        self.database = database
        self.repository = repository
        self.files = files

    def list_tasks(self, user_id: int, page: int, page_size: int) -> ReviewTaskPage:
        """返回会话用户的任务分页，不接受前端指定其他审稿人。"""
        with self.database.transaction() as connection:
            return self.repository.list_tasks(connection, user_id, page, page_size)

    def paper(self, user_id: int, task_id: int) -> ReviewPaper:
        """按当前时间和任务归属检查权限，返回匿名论文资料。"""
        with self.database.transaction() as connection:
            paper = self.repository.paper(connection, user_id, task_id)
            if paper is None:
                raise BusinessError('REVIEW_TASK_UNAVAILABLE', '评审任务未开放或已停止', 404)
            return paper

    def file(self, user_id: int, task_id: int, file_id: int) -> tuple[ReviewFile, Path]:
        """检查文件属于本人开放任务，再复用文件服务读取磁盘内容。

        返回匿名文件信息和磁盘路径，路由据此处理预览及下载。
        """
        paper = self.paper(user_id, task_id)
        item = next((item for item in [paper.body, *paper.attachments] if item.id == str(file_id)), None)
        if item is None:
            raise BusinessError('FILE_NOT_FOUND', '文件不存在或无权访问', 404)
        _, path = self.files.get_content(file_id, user_id)
        return item, path
