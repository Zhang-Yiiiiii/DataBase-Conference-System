from collections import Counter
from dataclasses import asdict, replace
from datetime import datetime
import hashlib
import json

from psycopg2.extensions import connection as DatabaseConnection

from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.conferences.service import ConferenceService
from app.modules.papers.lifecycle import PaperLifecycleService
from app.modules.assignments.matcher import AssignmentMatcher
from app.modules.assignments.repository import AssignmentRepository
from app.modules.assignments.types import Assignment, AssignmentSnapshot, AssignmentPlan, AssignmentShortage


def serialize_version(value: object) -> object:
    """版本计算时把时间和集合转换为稳定的JSON值。"""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    raise TypeError('版本数据类型不支持')


class AssignmentService:
    def __init__(self, database: Database, repository: AssignmentRepository,
                 conferences: ConferenceService, lifecycle: PaperLifecycleService) -> None:
        self.database = database
        self.repository = repository
        self.conferences = conferences
        self.lifecycle = lifecycle

    def add_task(self, conference_id: int, operator_id: int, paper_id: int, reviewer_id: int,
                 note: str, expected_etag: str) -> AssignmentPlan:
        """在当前会议分配方案中人工新增一条待发布审稿草案。

        允许跨领域指派（无关键词交集），但仍受送审资格、回避关系、每篇人数与审稿容量约束。

        Args:
            conference_id: 目标会议编号。
            operator_id: 当前操作的会议管理员用户编号。
            paper_id: 被分配的论文编号。
            reviewer_id: 被指派的审稿人用户编号。
            note: 人工指派原因，去空白后须为 1～500 字符。
            expected_etag: 前端读取方案时取得的乐观锁版本。

        Returns:
            保存成功后的最新完整分配方案及新版本 ETag。

        Raises:
            BusinessError: 原因长度不合法(422)、无权限(403)，或版本冲突、未到正文截止、
                违反回避/容量/人数约束(409)时抛出。
        """
        if not note.strip() or len(note.strip()) > 500:
            raise BusinessError('ASSIGNMENT_NOTE_REQUIRED', '人工选择原因须为1～500字', 422)
        with self.database.transaction() as connection:
            snapshot, etag = self.load(connection, conference_id, operator_id, generating=True)
            self.check_version(etag, expected_etag)
            # 将新配对并入当前全部非历史任务一并校验，防止超容量或重复分配
            pairs = tuple(Assignment(task.paper_id, task.reviewer_id) for task in snapshot.tasks if not task.historical)
            self.validate_pairs(conference_id, snapshot, pairs + (Assignment(paper_id, reviewer_id),))
            self.repository.add_manual(connection, conference_id, snapshot, paper_id, reviewer_id, note.strip())
            # 写入后重新加载快照以生成最新 ETag 与缺额统计
            saved, version = self.load(connection, conference_id, operator_id)
            return self.describe(conference_id, saved, version)

    def remove_task(self, conference_id: int, operator_id: int, task_id: int, expected_etag: str) -> AssignmentPlan:
        """移除本会议的一条未发布草案，已发布任务与历史记录禁止删除。

        Args:
            conference_id: 目标会议编号。
            operator_id: 当前操作的会议管理员用户编号。
            task_id: 待移除的评审任务编号。
            expected_etag: 前端读取方案时取得的乐观锁版本。

        Returns:
            移除后的最新完整分配方案及新版本 ETag。

        Raises:
            BusinessError: 任务不存在(404)、版本冲突或任务已发布/为历史记录(409)时抛出。
        """
        with self.database.transaction() as connection:
            snapshot, etag = self.load(connection, conference_id, operator_id)
            self.check_version(etag, expected_etag)
            task = next((task for task in snapshot.tasks if task.id == task_id), None)
            if task is None:
                raise BusinessError('ASSIGNMENT_TASK_NOT_FOUND', '本会议没有该任务', 404)
            if task.published_at is not None or task.historical:
                raise BusinessError('ASSIGNMENT_TASK_FIXED', '已发布任务和历史记录不能移除', 409)
            self.repository.remove_pending(connection, conference_id, task_id)
            saved, version = self.load(connection, conference_id, operator_id)
            return self.describe(conference_id, saved, version)

    def publish(self, conference_id: int, operator_id: int, expected_etag: str) -> AssignmentPlan:
        """重新校验当前方案并发布全部有效未发布草案。

        首次发布人和发布时间仅记录一次；允许存在缺额并随结果返回提醒。
        若无待发布任务则保持原状，不改写已发布任务的时间与匿名代号。

        Args:
            conference_id: 目标会议编号。
            operator_id: 执行发布的会议管理员用户编号。
            expected_etag: 前端读取方案时取得的乐观锁版本。

        Returns:
            发布后的最新完整分配方案（含缺额提醒与新版本 ETag）。

        Raises:
            BusinessError: 未到正文截止、版本冲突、配对失效、自动任务关键词失配或人工任务缺原因(409)时抛出。
        """
        with self.database.transaction() as connection:
            snapshot, etag = self.load(connection, conference_id, operator_id, generating=True)
            self.check_version(etag, expected_etag)
            tasks = [task for task in snapshot.tasks if not task.historical]
            # 发布前整表复核资格、回避与容量，防止生成后基础资料变动导致违规发布
            self.validate_pairs(conference_id, snapshot, tuple(Assignment(task.paper_id, task.reviewer_id) for task in tasks))
            matcher = AssignmentMatcher(conference_id, snapshot.target)
            papers = {paper.id: paper for paper in snapshot.papers}
            reviewers = {reviewer.id: reviewer for reviewer in snapshot.reviewers}
            for task in tasks:
                if task.published_at is not None:
                    continue
                # 自动草案发布前再次确认仍有关键词交集，避免专家修改领域后误发
                if task.assignment_source == 'auto' and matcher.score(papers[task.paper_id], reviewers[task.reviewer_id]) == 0:
                    raise BusinessError('ASSIGNMENT_MATCH_CHANGED', '自动任务的关键词已不匹配，请重新生成或改为填写原因的人工任务', 409)
                if task.assignment_source == 'manual' and not (task.assignment_note or '').strip():
                    raise BusinessError('ASSIGNMENT_NOTE_REQUIRED', '人工任务缺少选择原因', 409)
            if any(task.published_at is None for task in tasks):
                self.repository.publish_pending(connection, conference_id, operator_id)
            saved, version = self.load(connection, conference_id, operator_id)
            return self.describe(conference_id, saved, version)

    @staticmethod
    def check_version(current: str, expected: str) -> None:
        """版本变化时要求主动加载，防止旧页面调整新方案。"""
        if current != expected:
            raise BusinessError('ASSIGNMENT_CONFLICT', '方案或分配依据已变化，请重新加载', 409)

    @staticmethod
    def validate_pairs(conference_id: int, snapshot: AssignmentSnapshot, pairs: tuple[Assignment, ...]) -> None:
        """复用算法的任务校验，只检查给定配对，不生成新任务。"""
        try:
            AssignmentMatcher(conference_id, snapshot.target).validate(snapshot.papers, snapshot.reviewers, pairs)
        except ValueError:
            raise BusinessError('ASSIGNMENT_INVALID', '任务不满足论文资格、会议身份、回避、容量或每篇人数要求，也不能重复分配', 409) from None

    def load(self, connection: DatabaseConnection, conference_id: int, operator_id: int,
             generating: bool = False) -> tuple[AssignmentSnapshot, str]:
        """校验管理员权限，锁定会议并补查送审资格，读取分配快照及乐观锁版本。

        Args:
            connection: 外层事务连接。
            conference_id: 目标会议编号。
            operator_id: 当前操作用户编号。
            generating: 为 True 时强制要求会议已过正文截止时间。

        Returns:
            二元组 (snapshot, etag)：
                - snapshot: 锁内读取的论文、审稿人、回避及任务完整快照。
                - etag: 覆盖会议时间与全部快照数据的带双引号 SHA-256 版本号。

        Raises:
            BusinessError: 非本会议管理员(403)或 generating 为真但尚未正文截止(409)时抛出。
        """
        self.conferences.require_admin(connection, conference_id, operator_id)
        # 先锁会议时间线，保证后续资格补查与快照读取遵循统一锁顺序
        conference = self.conferences.conference_repository.get_timeline(connection, conference_id, for_update=True)
        assert conference is not None
        due = conference.paper_due_at is not None and self.database.now(connection) >= conference.paper_due_at
        if generating and not due:
            raise BusinessError('ASSIGNMENT_NOT_OPEN', '正文截止后才能生成评审分配方案', 409)
        if due:
            self.lifecycle.check_pending(connection, conference_id)
        snapshot = self.repository.snapshot(connection, conference_id)
        # 对时间线与全部分配依据序列化求哈希，任何依据变化都会使旧 ETag 失效
        content = json.dumps([conference.updated_at, conference.paper_due_at, asdict(snapshot)],
                             default=serialize_version, ensure_ascii=False, sort_keys=True)
        return snapshot, '"' + hashlib.sha256(content.encode()).hexdigest() + '"'

    def get_plan(self, conference_id: int, operator_id: int) -> AssignmentPlan:
        """读取真实已保存的方案及缺额；不存在方案时返回空任务和当前版本。"""
        with self.database.transaction() as connection:
            snapshot, etag = self.load(connection, conference_id, operator_id)
            return self.describe(conference_id, snapshot, etag)

    def generate(self, conference_id: int, operator_id: int, expected_etag: str) -> AssignmentPlan:
        """在同一事务内重新生成并保存待确认分配方案。

        有效论文的已发布任务保持固定，未发布草案全部重建，历史撤稿任务原样保留且不占容量。

        Args:
            conference_id: 目标会议编号。
            operator_id: 当前操作的会议管理员用户编号。
            expected_etag: 前端从 get_plan 获取的乐观锁版本。

        Returns:
            保存后的最新完整分配方案及新版本 ETag。

        Raises:
            BusinessError: 未到正文截止、版本冲突或已发布任务与最新资料冲突(409)时抛出。
        """
        with self.database.transaction() as connection:
            snapshot, etag = self.load(connection, conference_id, operator_id, generating=True)
            if expected_etag != etag:
                raise BusinessError('ASSIGNMENT_CONFLICT', '方案或分配依据已变化，请重新加载后生成', 409)
            # 仅提取非历史的已发布任务作为不可变动的固定输入
            fixed = tuple(Assignment(task.paper_id, task.reviewer_id) for task in snapshot.tasks
                          if task.published_at is not None and not task.historical)
            matcher = AssignmentMatcher(conference_id, snapshot.target)
            try:
                result = matcher.generate(snapshot.papers, snapshot.reviewers, fixed)
            except ValueError:
                raise BusinessError('ASSIGNMENT_INVALID_FIXED', '已发布任务与当前资格、回避或容量冲突，请核对分配资料', 409) from None
            self.repository.replace_pending(connection, conference_id, snapshot, result.assignments)
            saved, new_etag = self.load(connection, conference_id, operator_id)
            return self.describe(conference_id, saved, new_etag)

    @staticmethod
    def describe(conference_id: int, snapshot: AssignmentSnapshot, etag: str) -> AssignmentPlan:
        """基于数据库已保存任务汇总缺额原因、共同关键词与配对合法性。

        Args:
            conference_id: 目标会议编号。
            snapshot: 当前事务读取的分配快照。
            etag: 对应快照的乐观锁版本。

        Returns:
            组装完成、可直接返回给前端展示的 AssignmentPlan 对象。
        """
        matcher = AssignmentMatcher(conference_id, snapshot.target)
        counts = Counter(task.paper_id for task in snapshot.tasks)
        # 仅统计非历史任务占用的审稿人容量
        loads = Counter(task.reviewer_id for task in snapshot.tasks if not task.historical)
        shortages: list[AssignmentShortage] = []
        for paper in snapshot.papers:
            if not paper.eligible or counts[paper.id] >= snapshot.target:
                continue
            candidates = [reviewer for reviewer in snapshot.reviewers if reviewer.capacity > 0
                          and matcher.allowed(paper, reviewer) and matcher.score(paper, reviewer) > 0]
            assigned = {task.reviewer_id for task in snapshot.tasks if task.paper_id == paper.id}
            available = [reviewer for reviewer in candidates if reviewer.id not in assigned and loads[reviewer.id] < reviewer.capacity]
            # 相比纯算法多出“仍有可用候选但尚未生成/保存”这一状态提示
            reason = ('没有可自动匹配的审稿人' if not candidates else
                      '已保存任务尚未达到所需人数，请生成或调整分配' if available else
                      '符合条件的审稿人数不足' if len(assigned | {reviewer.id for reviewer in candidates}) < snapshot.target else
                      '候选审稿人的剩余容量不足，需要管理员调整')
            shortages.append(AssignmentShortage(paper.id, snapshot.target-counts[paper.id], len(candidates),
                                                reason))
        # 使用与分配相同的快照；人工调整后重新核对当前配对。
        papers = {paper.id: paper for paper in snapshot.papers}
        reviewers = {reviewer.id: reviewer for reviewer in snapshot.reviewers}
        tasks = tuple(replace(task,
            shared_keywords=tuple(sorted(matcher.shared_keywords(papers[task.paper_id], reviewers[task.reviewer_id]))),
            eligible_pair=matcher.allowed(papers[task.paper_id], reviewers[task.reviewer_id]))
            for task in snapshot.tasks)
        return AssignmentPlan(conference_id, snapshot.target, tasks, tuple(shortages), etag,
                              snapshot.paper_labels, snapshot.can_generate, snapshot.plan_exists, tuple(snapshot.reviewers))
