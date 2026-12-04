from datetime import datetime
from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.reviews.discussion_repository import DiscussionRepository
from app.modules.reviews.discussion_schemas import PaperReviews, DiscussionResponse, ReplyCreate, DiscussionPaper
from app.modules.reviews.publication import ReviewPublicationService


class DiscussionService:
    def __init__(self, database: Database, repository: DiscussionRepository, publication: ReviewPublicationService) -> None:
        self.database = database
        self.repository = repository
        self.publication = publication

    def paper_reviews(self, paper_id: int, user_id: int, conference_id: int | None = None) -> PaperReviews:
        """读取论文的初审意见列表（草稿不返回），并在到达窗口时顺带补查发布。

        Args:
            paper_id: 目标论文编号。
            user_id: 当前登录用户编号。
            conference_id: 仅管理路由传入，用于按会议管理员鉴权；为 None 时按提交人鉴权。

        Returns:
            包含当前可见初审列表、已收/目标数量及讨论窗口的 PaperReviews。

        Raises:
            BusinessError: 论文不存在或无权访问(404)时抛出。
        """
        with self.database.transaction() as connection:
            paper = self.repository.paper(connection,paper_id)
            if paper is None:
                raise BusinessError('PAPER_NOT_FOUND','论文不存在或无权访问',404)
            admin = conference_id is not None
            if (admin and (conference_id != paper.conference_id or not self.repository.is_admin(connection,conference_id,user_id))) or (not admin and paper.submitter_id != user_id):
                raise BusinessError('PAPER_NOT_FOUND','论文不存在或无权访问',404)
            now = self.database.now(connection)
            # 读取时顺带触发到期发布补查，避免等待 30 秒后台扫描
            self.publication.publish_paper(connection,paper,now)
            # 非管理员仅返回已发布的匿名初审，且在 rebuttal 开始前强制隐藏
            reviews = self.repository.reviews(connection,paper_id,not admin)
            if not admin and now < paper.starts_at:
                reviews = []
            return PaperReviews(paper_id=str(paper_id),paper_number=paper.paper_number,starts_at=paper.starts_at,
                due_at=paper.due_at,received_count=len(reviews),expected_count=max(paper.target_count,self.repository.task_count(connection,paper_id)),items=reviews)

    @staticmethod
    def lock_reason(paper: DiscussionPaper, published: bool, now: datetime, participant: bool) -> str | None:
        """只有作者提交人与对应审稿人能在开放窗口发表回复。"""
        if not participant:
            return '会议管理员只可查看讨论'
        if paper.stopped:
            return '论文已停止评审'
        if not published or now < paper.starts_at:
            return '讨论尚未开放'
        if now >= paper.due_at:
            return '回复截止时间已到'
        return None

    def discussion(self, task_id: int, user_id: int, page: int = 1, page_size: int = 20,
                   reply: ReplyCreate | None = None) -> DiscussionResponse:
        """分页读取或发表双向讨论回复，发言身份由登录用户与任务归属决定。

        发表前在会议与论文锁内补查发布状态及窗口；回复仅作复评参考，不改变评分。

        Args:
            task_id: 目标评审任务编号。
            user_id: 当前登录用户编号（提交人、该任务审稿人或会议管理员）。
            page: 页码，从 1 开始。
            page_size: 每页回复条数。
            reply: 非空时发表新回复并自动跳转至最后一页；为 None 时仅读取。

        Returns:
            包含对应初审意见、可回复状态及当前页回复列表的 DiscussionResponse。

        Raises:
            BusinessError: 讨论未开放或无权访问(404)、当前窗口/角色禁止发言(409)时抛出。
        """
        with self.database.transaction() as connection:
            owner = self.repository.task_owner(connection,task_id)
            if owner is None:
                raise BusinessError('DISCUSSION_NOT_FOUND','讨论不存在或无权访问',404)
            paper = self.repository.paper(connection,owner[0])
            assert paper is not None
            # 仅论文提交人与该任务对应审稿人为发言参与方，同论文其他审稿人无权访问
            participant = user_id in {paper.submitter_id,owner[1]}
            admin = self.repository.is_admin(connection,paper.conference_id,user_id)
            if not participant and not admin:
                raise BusinessError('DISCUSSION_NOT_FOUND','讨论不存在或无权访问',404)
            now = self.database.now(connection)
            self.publication.publish_paper(connection,paper,now)
            reviews = self.repository.reviews(connection,paper.id,not admin)
            review = next((item for item in reviews if item.task_id==str(task_id)),None)
            if review is None or (not admin and now < paper.starts_at):
                raise BusinessError('DISCUSSION_NOT_FOUND','讨论尚未开放或无权访问',404)
            reason = self.lock_reason(paper,review.published_at is not None,now,participant)
            if reply is not None:
                if reason is not None:
                    raise BusinessError('DISCUSSION_LOCKED',reason,409)
                self.repository.add_reply(connection,task_id,user_id,reply.content,now)
                # 发表后返回最后一页，双方都可刷新立即看到。
                _,total = self.repository.replies(connection,task_id,paper.submitter_id,1,page_size)
                page = max(1,(total+page_size-1)//page_size)
            items,total = self.repository.replies(connection,task_id,paper.submitter_id,page,page_size)
            return DiscussionResponse(review=review,due_at=paper.due_at,can_reply=reason is None,lock_reason=reason,
                                      items=items,total=total,page=page,page_size=page_size)
