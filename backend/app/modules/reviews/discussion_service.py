from datetime import datetime

from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.reviews.discussion_repository import DiscussionRepository
from app.modules.reviews.discussion_schemas import DiscussionPaper, DiscussionResponse, PaperReviews, ReplyCreate
from app.modules.reviews.publication import ReviewPublicationService


class DiscussionService:
    def __init__(self, database: Database, repository: DiscussionRepository, publication: ReviewPublicationService) -> None:
        self.database = database
        self.repository = repository
        self.publication = publication

    def paper_reviews(self, paper_id: int, user_id: int, conference_id: int | None = None) -> PaperReviews:
        """读取论文的初审意见列表（草稿不返回），并在到达窗口时顺带补查发布。

        conference_id 非空表示管理员入口，为空表示论文提交人（作者）入口。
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
        """判断当前是否允许发表讨论回复；返回 None 表示可发言，否则返回锁定原因。"""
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
        """分页读取或发表双向讨论回复；发言身份由登录用户与任务归属自动判定。

        reply 为 None 时仅读取；非空时发表新回复并自动跳转到最后一页。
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
