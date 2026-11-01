import hashlib
from datetime import datetime,timedelta
from psycopg2.extensions import connection as DatabaseConnection
from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.decisions.repository import DecisionRepository
from app.modules.decisions.schemas import DecisionContext,DecisionResponse,DecisionForm,AuthorDecision
from app.modules.reviews.discussion_repository import DiscussionRepository
from app.modules.reviews.publication import ReviewPublicationRepository
from app.modules.notifications.service import NotificationService


class DecisionService:
    def __init__(self, database: Database, repository: DecisionRepository, notifications: NotificationService) -> None:
        self.database=database
        self.repository=repository
        self.notifications=notifications
        self.papers=DiscussionRepository()

    @staticmethod
    def etag(state: DecisionContext) -> str:
        """版本包含意见进度、期限和决定，管理员确认前必须看过最新依据。"""
        return '"'+hashlib.sha256(state.model_dump_json().encode()).hexdigest()+'"'

    @staticmethod
    def response(state: DecisionContext, now: datetime) -> DecisionResponse:
        """缺失数量按目标人数和已分配任务计算，缺失不转换为拒绝或分数。"""
        expected=max(state.paper.target_count,len(state.reviews))
        completed=sum(item.reassessment is not None for item in state.reviews)
        reason=None
        if state.paper.stopped: reason='论文已停止评审'
        elif state.eligibility!='eligible': reason='论文不具备送审资格'
        elif state.record and state.record.published_at: reason='录用结果已发布，决定已锁定'
        elif now<state.reassessment_due_at: reason='复评尚未截止'
        return DecisionResponse(paper_id=str(state.paper.id),paper_number=state.paper.paper_number,decision=state.record,
            reassessment_due_at=state.reassessment_due_at,decision_publish_at=state.decision_publish_at,final_due_at=state.final_due_at,
            expected_count=expected,completed_count=completed,missing_count=max(0,expected-completed),reviews=state.reviews,
            can_confirm=reason is None,lock_reason=reason,can_exit=bool(not state.paper.stopped and state.record and state.record.published_at and state.record.decision=='accept'),
            exited_at=state.exited_at,exit_reason=state.exit_reason)

    def publish_due(self, connection: DatabaseConnection, state: DecisionContext, now: datetime) -> None:
        """到时发布已确认结果，发布事实、消息和邮件共用当前事务。

        state是加锁后读取的论文与决定，now是当前数据库时间。
        尚未确认的论文只提醒管理员，已有发布事实时直接返回。
        """
        if state.paper.stopped or state.eligibility!='eligible' or now<state.decision_publish_at or now<state.reassessment_due_at:
            return
        if state.record is None:
            with connection.cursor() as cursor:
                cursor.execute('SELECT user_id FROM conference_admins WHERE conference_id=%s',(state.paper.conference_id,))
                admins=[row[0] for row in cursor.fetchall()]
            for user_id in admins:
                ReviewPublicationRepository().message(connection,state.paper,user_id,f'decision-missing:{state.paper.id}',
                    '论文决定待确认',f'论文 {state.paper.paper_number} 已到结果发布时间，请确认录用决定。','admin_reminder')
            return
        if state.record.published_at is not None:
            return
        self.repository.publish(connection,state.paper.id,now)
        message_id=self.repository.notify_author(connection,state)
        label='录用' if state.record.decision=='accept' else '未录用'
        self.notifications.enqueue_notice(connection,f'decision-published:{state.paper.id}',message_id,state.paper.email,
            '学术会议系统：论文结果已发布',f'论文 {state.paper.paper_number} 的结果为{label}。请登录会议系统，在“我的论文”查看决定理由。',now+timedelta(days=7))

    def managed(self, conference_id: int, paper_id: int, user_id: int, form: DecisionForm | None = None,
                expected_etag: str | None = None, exit_reason: str | None = None) -> tuple[DecisionResponse,str]:
        """管理员读取、确认决定或记录退出，全部操作共用会议和论文锁。

        conference_id和paper_id定位会议内论文，user_id是当前登录用户。
        form为人工决定，exit_reason为退出原因，两者均为空时只读取。
        expected_etag是页面读取时的版本；截止、版本及缺失确认均在锁内检查。
        """
        with self.database.transaction() as connection:
            paper=self.papers.paper(connection,paper_id)
            if paper is None or paper.conference_id!=conference_id or not self.papers.is_admin(connection,conference_id,user_id):
                raise BusinessError('PAPER_NOT_FOUND','论文不存在或无本会议管理权限',404)
            state=self.repository.load(connection,paper)
            now=self.database.now(connection)
            self.publish_due(connection,state,now)
            state=self.repository.load(connection,paper)
            response=self.response(state,now)
            if exit_reason is not None and state.exited_at is not None:
                return response,self.etag(state)
            if form is not None or exit_reason is not None:
                if expected_etag!=self.etag(state):
                    raise BusinessError('DECISION_CONFLICT','论文状态或评审依据已变化，请重新加载',409)
                if exit_reason is not None:
                    if not response.can_exit:
                        raise BusinessError('EXIT_UNAVAILABLE','仅已发布录用且尚未退出的论文可以办理退出',409)
                    self.repository.exit(connection,paper_id,user_id,exit_reason,now)
                else:
                    assert form is not None
                    if not response.can_confirm:
                        raise BusinessError('DECISION_LOCKED',response.lock_reason or '不能确认决定',409)
                    if response.missing_count and not form.acknowledge_missing:
                        raise BusinessError('MISSING_REVIEWS_ACK_REQUIRED','仍有缺失复评，请明确确认已知晓后再决定',422)
                    if state.record is None or (state.record.decision,state.record.reason)!=(form.decision,form.reason):
                        self.repository.confirm(connection,paper_id,user_id,form,now,state.record is not None)
                    state=self.repository.load(connection,paper)
                    self.publish_due(connection,state,now)
                paper=self.papers.paper(connection,paper_id)
                assert paper is not None
                state=self.repository.load(connection,paper)
            return self.response(state,now),self.etag(state)

    def author(self, paper_id: int, user_id: int) -> AuthorDecision:
        """提交人只读取已发布结果，结果保留原值并另列退出事实。"""
        with self.database.transaction() as connection:
            paper=self.papers.paper(connection,paper_id)
            if paper is None or paper.submitter_id!=user_id:
                raise BusinessError('DECISION_NOT_FOUND','结果未发布或无权访问',404)
            state=self.repository.load(connection,paper)
            self.publish_due(connection,state,self.database.now(connection))
            state=self.repository.load(connection,paper)
            if state.record is None or state.record.published_at is None:
                raise BusinessError('DECISION_NOT_FOUND','结果尚未发布',404)
            return AuthorDecision(paper_id=str(paper_id),decision=state.record,final_due_at=state.final_due_at,
                                  exited_at=state.exited_at,exit_reason=state.exit_reason)

    def check_due(self) -> int:
        """定时发布结果或提醒缺失决定，重启后可继续补查。"""
        with self.database.transaction() as connection:
            papers=self.repository.due_papers(connection)
        published=0
        for paper_id in papers:
            with self.database.transaction() as connection:
                paper=self.papers.paper(connection,paper_id)
                if paper is None: continue
                before=self.repository.load(connection,paper)
                self.publish_due(connection,before,self.database.now(connection))
                after=self.repository.load(connection,paper)
                if after.record and after.record.published_at and (before.record is None or before.record.published_at is None):
                    published+=1
        return published
