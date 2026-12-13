"""定义作者回复与审稿讨论的业务操作。"""

from datetime import datetime

from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.reviews.discussion_repository import DiscussionRepository
from app.modules.reviews.discussion_schemas import DiscussionPaper, DiscussionResponse, PaperReviews, ReplyCreate
from app.modules.reviews.initial_publication import ReviewPublicationService


class DiscussionService:
    """处理论文评审的业务操作。

    Attributes:
        database: 提供应用数据库连接和事务的对象。
        repository: 负责当前模块与数据库读写的业务仓储。
        publication: 处理论文初审意见发布及相关通知的服务。
    """
    def __init__(self, database: Database, repository: DiscussionRepository, publication: ReviewPublicationService) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            database: 提供应用数据库连接和事务的对象。
            repository: 负责当前模块与数据库读写的业务仓储。
            publication: 处理论文初审意见发布及相关通知的服务。
        """
        self.database = database
        self.repository = repository
        self.publication = publication

    def paper_reviews(self, paper_id: int, user_id: int, conference_id: int | None = None) -> PaperReviews:
        """作者或会议管理员查看指定论文可见的初审意见。

        conference_id 为空时只返回已对作者发布的意见，传入时使用会议管理入口。

        Args:
            paper_id: 目标论文的编号。
            user_id: 目标用户账号的编号。
            conference_id: 为空时按作者权限查看已发布意见，传入时按会议管理权限查询。

        Returns:
            当前角色可查看的初审意见、意见数量及讨论时段。

        Raises:
            BusinessError: 论文不存在或无权访问。
        """
        with self.database.transaction() as connection:
            # 1. 锁定会议与论文，并按角色（会议管理员 vs 论文提交人）校验访问权限
            paper = self.repository.paper(connection, paper_id)
            if paper is None:
                raise BusinessError('PAPER_NOT_FOUND', '论文不存在或无权访问', 404)

            admin = conference_id is not None
            if (
                admin
                and (conference_id != paper.conference_id or not self.repository.is_admin(connection, conference_id, user_id))
            ) or (not admin and paper.submitter_id != user_id):
                raise BusinessError('PAPER_NOT_FOUND', '论文不存在或无权访问', 404)

            # 2. 读取时顺带懒触发一次到期发布补查，避免等待后台定时任务
            now = self.database.now(connection)
            self.publication.publish_paper(connection, paper, now)

            # 3. 管理员可看所有已提交初审；作者仅看已发布匿名初审，且 rebuttal 开始前强制隐藏
            reviews = self.repository.reviews(connection, paper_id, not admin)
            if not admin and now < paper.starts_at:
                reviews = []  # 未到讨论开始时刻前，对作者屏蔽全部初审意见

            expected_count = max(paper.target_count, self.repository.task_count(connection, paper_id))
            return PaperReviews(
                paper_id=str(paper_id),
                paper_number=paper.paper_number,
                starts_at=paper.starts_at,
                due_at=paper.due_at,
                received_count=len(reviews),
                expected_count=expected_count,
                items=reviews,
            )

    @staticmethod
    def lock_reason(paper: DiscussionPaper, published: bool, now: datetime, participant: bool) -> str | None:
        """判断评审讨论当前是否开放并说明受限原因。

        Args:
            paper: 本次处理的论文及其业务状态。
            published: 初审意见是否已经向论文作者发布。
            now: 判定业务窗口所使用的当前时间。
            participant: 当前访问者在该条讨论中的参与身份。

        Returns:
            讨论不可回复时的具体原因，可回复时返回 None。
        """
        if not participant:
            return '会议管理员只可查看讨论'  # 管理员只读旁观，不参与作者与审稿人对话
        if paper.stopped:
            return '论文已停止评审'
        if not published or now < paper.starts_at:
            return '讨论尚未开放'
        if now >= paper.due_at:
            return '回复截止时间已到'
        return None

    def discussion(
        self,
        task_id: int,
        user_id: int,
        page: int = 1,
        page_size: int = 20,
        reply: ReplyCreate | None = None,
    ) -> DiscussionResponse:
        """评审讨论参与者查看或发表指定初审任务的回复。

        reply 为 None 时只读取讨论页，传入内容时发表并返回最后一页。作者与对应审稿人按回复期限发言。

        Args:
            task_id: 目标审稿任务的编号。
            user_id: 目标用户账号的编号。
            page: 从 1 开始的页码。
            page_size: 每页最多返回的记录数。
            reply: 为空时读取讨论，传入内容时发表回复。

        Returns:
            供界面展示的业务详情和当前可执行的操作。

        Raises:
            BusinessError: 讨论不存在或无权访问、讨论尚未开放或无权访问。
        """
        with self.database.transaction() as connection:
            # 1. 反查任务归属并锁定会议与论文，校验访问者身份（仅提交人、本任务审稿人或会议管理员可见）
            owner = self.repository.task_owner(connection, task_id)  # 返回 (paper_id, reviewer_id)
            if owner is None:
                raise BusinessError('DISCUSSION_NOT_FOUND', '讨论不存在或无权访问', 404)

            paper = self.repository.paper(connection, owner[0])
            assert paper is not None

            participant = user_id in {paper.submitter_id, owner[1]}  # 同论文其他审稿人无权窥探本讨论
            admin = self.repository.is_admin(connection, paper.conference_id, user_id)
            if not participant and not admin:
                raise BusinessError('DISCUSSION_NOT_FOUND', '讨论不存在或无权访问', 404)

            # 2. 懒触发到期发布，并找到当前任务对应的初审意见
            now = self.database.now(connection)
            self.publication.publish_paper(connection, paper, now)

            reviews = self.repository.reviews(connection, paper.id, not admin)
            review = next((item for item in reviews if item.task_id == str(task_id)), None)
            if review is None or (not admin and now < paper.starts_at):
                raise BusinessError('DISCUSSION_NOT_FOUND', '讨论尚未开放或无权访问', 404)

            # 3. 判定是否允许发言；若本次为发帖请求，校验未锁定后写入数据库
            reason = self.lock_reason(paper, review.published_at is not None, now, participant)
            if reply is not None:
                if reason is not None:
                    raise BusinessError('DISCUSSION_LOCKED', reason, 409)

                self.repository.add_reply(connection, task_id, user_id, reply.content, now)

                # 发表后自动切到最后一页，方便发言者立刻看到最新回复
                _, total = self.repository.replies(connection, task_id, paper.submitter_id, 1, page_size)
                page = max(1, (total + page_size - 1) // page_size)

            # 4. 读取当前页回复列表并返回完整讨论上下文
            items, total = self.repository.replies(connection, task_id, paper.submitter_id, page, page_size)
            return DiscussionResponse(
                review=review,
                due_at=paper.due_at,
                can_reply=reason is None,
                lock_reason=reason,
                items=items,
                total=total,
                page=page,
                page_size=page_size,
            )
