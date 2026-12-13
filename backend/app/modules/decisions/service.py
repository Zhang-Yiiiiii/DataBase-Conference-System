"""提供录用决定的业务操作。"""

import hashlib
from datetime import datetime, timedelta

from psycopg2.extensions import connection as DatabaseConnection

from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.decisions.repository import DecisionRepository
from app.modules.decisions.schemas import (
    AuthorDecision,
    DecisionContext,
    DecisionForm,
    DecisionResponse,
)
from app.modules.notifications.mail_service import NotificationService
from app.modules.reviews.discussion_repository import DiscussionRepository
from app.modules.reviews.initial_publication import ReviewPublicationRepository


class DecisionService:
    """处理录用决定的业务操作。

    Attributes:
        database: 提供应用数据库连接和事务的对象。
        repository: 负责当前模块与数据库读写的业务仓储。
        notifications: 记录站内通知并生成业务邮件任务的服务。
        papers: 本次业务操作涉及的论文资料或分配候选论文。
    """
    def __init__(
        self,
        database: Database,
        repository: DecisionRepository,
        notifications: NotificationService,
    ) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            database: 提供应用数据库连接和事务的对象。
            repository: 负责当前模块与数据库读写的业务仓储。
            notifications: 记录站内通知并生成业务邮件任务的服务。
        """
        self.database = database
        self.repository = repository
        self.notifications = notifications
        self.papers = DiscussionRepository()

    @staticmethod
    def etag(state: DecisionContext) -> str:
        """根据评审进度、有效期限和当前决定计算 SHA-256 乐观锁版本。

        只要期间有新复评提交、期限调整或决定变化，版本都会改变，确保管理员确认决定前看到的是最新依据。

        Args:
            state: 用于本次判断的业务状态和关联资料。

        Returns:
            根据当前业务状态生成的编辑版本。
        """
        return '"' + hashlib.sha256(state.model_dump_json().encode()).hexdigest() + '"'

    @staticmethod
    def response(state: DecisionContext, now: datetime) -> DecisionResponse:
        """组装管理端响应，计算复评完成/缺失数量与按钮可用状态。

        Args:
            state: 用于本次判断的业务状态和关联资料。
            now: 判定业务窗口所使用的当前时间。

        Returns:
            供界面展示的业务详情和当前可执行的操作。
        """
        # 1. 统计应评数、已完成复评数和缺失数（缺失不自动折算为拒稿或分数）
        expected = max(state.paper.target_count, len(state.reviews))
        completed = sum(item.reassessment is not None for item in state.reviews)

        # 2. 判断当前是否允许确认/修改录用决定，不允许时给出具体锁定原因
        reason = None
        if state.paper.stopped:
            reason = "论文已停止评审"
        elif state.eligibility != "eligible":
            reason = "论文不具备送审资格"
        elif state.record and state.record.published_at:
            reason = "录用结果已发布，决定已锁定"
        elif now < state.reassessment_due_at:
            reason = "复评尚未截止"

        # 3. 只有已发布“录用”且未停止评审的论文，才允许办理录用后退出
        can_exit = bool(
            not state.paper.stopped
            and state.record
            and state.record.published_at
            and state.record.decision == "accept"
        )

        return DecisionResponse(
            paper_id=str(state.paper.id),
            paper_number=state.paper.paper_number,
            decision=state.record,
            reassessment_due_at=state.reassessment_due_at,
            decision_publish_at=state.decision_publish_at,
            final_due_at=state.final_due_at,
            expected_count=expected,
            completed_count=completed,
            missing_count=max(0, expected - completed),
            reviews=state.reviews,
            can_confirm=reason is None,
            lock_reason=reason,
            can_exit=can_exit,
            exited_at=state.exited_at,
            exit_reason=state.exit_reason,
        )

    def publish_due(
        self, connection: DatabaseConnection, state: DecisionContext, now: datetime
    ) -> None:
        """发布已到期的录用决定或提醒管理员补录结果。

        每篇论文只发布一次。发布时同时安排作者的站内消息与邮件。

        Args:
            connection: 外层已持有会议与论文锁的事务连接。
            state: 锁内读取的论文评审与决定上下文。
            now: 数据库当前时间。
        """
        # 1. 论文已停止、无送审资格、或尚未到发布/复评截止时刻，直接跳过
        if (
            state.paper.stopped
            or state.eligibility != "eligible"
            or now < state.decision_publish_at
            or now < state.reassessment_due_at
        ):
            return

        # 2. 已到发布时间但管理员还没确认决定：向本会议全部管理员发幂等站内提醒
        if state.record is None:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT user_id FROM conference_admins WHERE conference_id = %s",
                    (state.paper.conference_id,),
                )
                admins = [row[0] for row in cursor.fetchall()]

            for user_id in admins:
                ReviewPublicationRepository().message(
                    connection,
                    state.paper,
                    user_id,
                    f"decision-missing:{state.paper.id}",
                    "论文决定待确认",
                    f"论文 {state.paper.paper_number} 已到结果发布时间，请确认录用决定。",
                    "admin_reminder",
                )
            return

        # 3. 已经发布过则不再重复处理
        if state.record.published_at is not None:
            return

        # 4. 首次发布：同事务写入发布时间、生成作者站内信并入队邮件通知
        self.repository.publish(connection, state.paper.id, now)
        message_id = self.repository.notify_author(connection, state)
        label = "录用" if state.record.decision == "accept" else "未录用"
        self.notifications.enqueue_notice(
            connection,
            f"decision-published:{state.paper.id}",
            message_id,
            state.paper.email,
            "学术会议系统：论文结果已发布",
            f"论文 {state.paper.paper_number} 的结果为{label}。请登录会议系统，在“我的论文”查看决定理由。",
            now + timedelta(days=7),
        )

    def managed(
        self,
        conference_id: int,
        paper_id: int,
        user_id: int,
        form: DecisionForm | None = None,
        expected_etag: str | None = None,
        exit_reason: str | None = None,
    ) -> tuple[DecisionResponse, str]:
        """允许会议管理员查看录用依据、确认决定或办理退出。

        form 和 exit_reason 均为空时仅读取。传入 form 时保存决定，传入 exit_reason 时办理录用后退出。写操作须提供当
        前版本。

        Args:
            conference_id: 目标会议编号。
            paper_id: 目标论文编号。
            user_id: 当前操作的会议管理员用户编号。
            form: 确认录用结果时传入。与 exit_reason 均为空时仅读取。
            expected_etag: 写操作必传的乐观锁版本（覆盖评审进度、期限与现有决定）。
            exit_reason: 为已录用论文办理退出时填写的原因。

        Returns:
            二元组，依次为录用依据及决定的响应对象、当前编辑版本。

        Raises:
            BusinessError: 论文不存在或无本会议管理权限、论文状态或评审依据已变化，请重新加载、仅已发布录用且尚未退出的论文可以办理退
                出。
        """
        with self.database.transaction() as connection:
            # 1. 锁定会议与论文，并校验论文归属及当前用户的会议管理员权限
            paper = self.papers.paper(connection, paper_id)
            if (
                paper is None
                or paper.conference_id != conference_id
                or not self.papers.is_admin(connection, conference_id, user_id)
            ):
                raise BusinessError(
                    "PAPER_NOT_FOUND", "论文不存在或无本会议管理权限", 404
                )

            # 2. 加载上下文并在读写前懒触发一次到期发布，确保状态实时最新
            state = self.repository.load(connection, paper)
            now = self.database.now(connection)
            self.publish_due(connection, state, now)
            state = self.repository.load(connection, paper)
            response = self.response(state, now)

            # 3. 若论文已经办理过退出，重复提交退出请求时直接幂等返回
            if exit_reason is not None and state.exited_at is not None:
                return response, self.etag(state)

            # 4. 写操作分支（确认决定 或 办理录用后退出）：先验乐观锁 ETag
            if form is not None or exit_reason is not None:
                if expected_etag != self.etag(state):
                    raise BusinessError(
                        "DECISION_CONFLICT", "论文状态或评审依据已变化，请重新加载", 409
                    )

                if exit_reason is not None:
                    # 4a. 办理录用后退出
                    if not response.can_exit:
                        raise BusinessError(
                            "EXIT_UNAVAILABLE",
                            "仅已发布录用且尚未退出的论文可以办理退出",
                            409,
                        )
                    self.repository.exit(
                        connection, paper_id, user_id, exit_reason, now
                    )
                else:
                    # 4b. 确认或修改录用决定
                    assert form is not None
                    if not response.can_confirm:
                        raise BusinessError(
                            "DECISION_LOCKED",
                            response.lock_reason or "不能确认决定",
                            409,
                        )
                    if response.missing_count and not form.acknowledge_missing:
                        raise BusinessError(
                            "MISSING_REVIEWS_ACK_REQUIRED",
                            "仍有缺失复评，请明确确认已知晓后再决定",
                            422,
                        )

                    if state.record is None or (
                        state.record.decision,
                        state.record.reason,
                    ) != (form.decision, form.reason):
                        self.repository.confirm(
                            connection,
                            paper_id,
                            user_id,
                            form,
                            now,
                            state.record is not None,
                        )

                    # 若确认决定时已过计划发布时间，立即触发发布并通知作者
                    state = self.repository.load(connection, paper)
                    self.publish_due(connection, state, now)

                # 5. 重新加载最新论文和决定状态，生成新版本 ETag
                paper = self.papers.paper(connection, paper_id)
                assert paper is not None
                state = self.repository.load(connection, paper)

            return self.response(state, now), self.etag(state)

    def author(self, paper_id: int, user_id: int) -> AuthorDecision:
        """论文提交人查看已经对作者公开的录用结果。

        若结果已到发布时间，查询时补办到期发布。

        Args:
            paper_id: 目标论文的编号。
            user_id: 目标用户账号的编号。

        Returns:
            已向作者发布的录用或拒稿结果、决定理由和可用的定稿入口信息。

        Raises:
            BusinessError: 结果未发布或无权访问、结果尚未发布。
        """
        with self.database.transaction() as connection:
            # 1. 确认论文存在且当前用户是该论文提交人
            paper = self.papers.paper(connection, paper_id)
            if paper is None or paper.submitter_id != user_id:
                raise BusinessError("DECISION_NOT_FOUND", "结果未发布或无权访问", 404)

            # 2. 懒触发到期发布并读取最新结果
            state = self.repository.load(connection, paper)
            self.publish_due(connection, state, self.database.now(connection))
            state = self.repository.load(connection, paper)

            # 3. 未到发布时间或管理员尚未确认决定时，对作者保持不可见
            if state.record is None or state.record.published_at is None:
                raise BusinessError("DECISION_NOT_FOUND", "结果尚未发布", 404)

            return AuthorDecision(
                paper_id=str(paper_id),
                decision=state.record,
                final_due_at=state.final_due_at,
                exited_at=state.exited_at,
                exit_reason=state.exit_reason,
            )

    def check_due(self) -> int:
        """后台定时任务入口：逐篇扫描到点论文，发布结果或提醒管理员补录。

        Returns:
            本次操作统计或处理的记录数量。
        """
        with self.database.transaction() as connection:
            papers = self.repository.due_papers(connection)

        published = 0
        # 逐篇独立事务处理，避免单篇异常阻塞其他论文结果发布
        for paper_id in papers:
            with self.database.transaction() as connection:
                paper = self.papers.paper(connection, paper_id)
                if paper is None:
                    continue

                before = self.repository.load(connection, paper)
                self.publish_due(connection, before, self.database.now(connection))
                after = self.repository.load(connection, paper)

                if (
                    after.record
                    and after.record.published_at
                    and (before.record is None or before.record.published_at is None)
                ):
                    published += 1

        return published
