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
        """在到达结果发布时间后发布已确认的录用决定，或提醒管理员补录缺失决定。

        发布记录、站内消息与邮件入队共用当前事务，已发布论文直接跳过。

        Args:
            connection: 外层已持有会议与论文锁的事务连接。
            state: 锁内读取的论文评审与决定上下文。
            now: 数据库当前时间。
        """
        if state.paper.stopped or state.eligibility!='eligible' or now<state.decision_publish_at or now<state.reassessment_due_at:
            return
        # 到时仍未确认决定时，按幂等事件键向本会议所有管理员发送站内提醒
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
        # 写入发布时间并同步生成作者站内通知与邮件任务
        self.repository.publish(connection,state.paper.id,now)
        message_id=self.repository.notify_author(connection,state)
        label='录用' if state.record.decision=='accept' else '未录用'
        self.notifications.enqueue_notice(connection,f'decision-published:{state.paper.id}',message_id,state.paper.email,
            '学术会议系统：论文结果已发布',f'论文 {state.paper.paper_number} 的结果为{label}。请登录会议系统，在“我的论文”查看决定理由。',now+timedelta(days=7))

    def managed(self, conference_id: int, paper_id: int, user_id: int, form: DecisionForm | None = None,
                expected_etag: str | None = None, exit_reason: str | None = None) -> tuple[DecisionResponse,str]:
        """管理员读取录用依据、确认录用决定或办理录用后退出（全程共用会议和论文锁）。

        Args:
            conference_id: 目标会议编号。
            paper_id: 目标论文编号。
            user_id: 当前操作的会议管理员用户编号。
            form: 确认或修改录用决定时传入的表单；与 exit_reason 均为空时为只读查询。
            expected_etag: 写操作必传的乐观锁版本（覆盖评审进度、期限与现有决定）。
            exit_reason: 办理录用后退出时填写的原因。

        Returns:
            二元组 (response, etag)：
                - response: 最新录用决定与复评汇总信息。
                - etag: 最新状态对应的乐观锁版本号。

        Raises:
            BusinessError: 无权访问/论文不存在(404)、版本冲突或状态锁定(409)、
                存在缺失复评却未确认知晓(422)时抛出。
        """
        with self.database.transaction() as connection:
            paper=self.papers.paper(connection,paper_id)
            if paper is None or paper.conference_id!=conference_id or not self.papers.is_admin(connection,conference_id,user_id):
                raise BusinessError('PAPER_NOT_FOUND','论文不存在或无本会议管理权限',404)
            state=self.repository.load(connection,paper)
            now=self.database.now(connection)
            # 读取与写操作前先补查到期发布，确保状态实时一致
            self.publish_due(connection,state,now)
            state=self.repository.load(connection,paper)
            response=self.response(state,now)
            # 已退出论文重复提交退出请求时幂等返回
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
                    # 若确认决定时已过计划发布时间，立即触发发布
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
