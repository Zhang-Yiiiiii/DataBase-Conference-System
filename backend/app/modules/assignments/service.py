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
        """人工新增草案。note解释选择原因，可跨领域，但不能绕过回避、人数和容量。"""
        if not note.strip() or len(note.strip()) > 500:
            raise BusinessError('ASSIGNMENT_NOTE_REQUIRED', '人工选择原因须为1～500字', 422)
        with self.database.transaction() as connection:
            snapshot, etag = self.load(connection, conference_id, operator_id, generating=True)
            self.check_version(etag, expected_etag)
            pairs = tuple(Assignment(task.paper_id, task.reviewer_id) for task in snapshot.tasks if not task.historical)
            self.validate_pairs(conference_id, snapshot, pairs + (Assignment(paper_id, reviewer_id),))
            self.repository.add_manual(connection, conference_id, snapshot, paper_id, reviewer_id, note.strip())
            saved, version = self.load(connection, conference_id, operator_id)
            return self.describe(conference_id, saved, version)

    def remove_task(self, conference_id: int, operator_id: int, task_id: int, expected_etag: str) -> AssignmentPlan:
        """移除本会议未发布草案，已发布任务与历史记录不能删除。"""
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
        """重新校验当前方案并发布全部有效草案，首次发布人和时间只写一次。

        缺额允许保留并返回提醒；任务按发布事实及会议审稿开始时间开放。
        没有待发布任务时保持原结果，不改写已发布任务的时间和匿名代号。
        """
        with self.database.transaction() as connection:
            snapshot, etag = self.load(connection, conference_id, operator_id, generating=True)
            self.check_version(etag, expected_etag)
            tasks = [task for task in snapshot.tasks if not task.historical]
            self.validate_pairs(conference_id, snapshot, tuple(Assignment(task.paper_id, task.reviewer_id) for task in tasks))
            matcher = AssignmentMatcher(conference_id, snapshot.target)
            papers = {paper.id: paper for paper in snapshot.papers}
            reviewers = {reviewer.id: reviewer for reviewer in snapshot.reviewers}
            for task in tasks:
                if task.published_at is not None:
                    continue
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
        """检查本会议管理员权限，锁会议并补查到期资格，再读取算法快照及版本。

        connection来自外层事务；generating为真时必须已过正文截止。
        版本同时包含会议时间、论文资格/作者/关键词、审稿人容量/关键词、回避与任务。
        """
        self.conferences.require_admin(connection, conference_id, operator_id)
        conference = self.conferences.conference_repository.get_timeline(connection, conference_id, for_update=True)
        assert conference is not None
        due = conference.paper_due_at is not None and self.database.now(connection) >= conference.paper_due_at
        if generating and not due:
            raise BusinessError('ASSIGNMENT_NOT_OPEN', '正文截止后才能生成评审分配方案', 409)
        if due:
            self.lifecycle.check_pending(connection, conference_id)
        snapshot = self.repository.snapshot(connection, conference_id)
        content = json.dumps([conference.updated_at, conference.paper_due_at, asdict(snapshot)],
                             default=serialize_version, ensure_ascii=False, sort_keys=True)
        return snapshot, '"' + hashlib.sha256(content.encode()).hexdigest() + '"'

    def get_plan(self, conference_id: int, operator_id: int) -> AssignmentPlan:
        """读取真实已保存的方案及缺额；不存在方案时返回空任务和当前版本。"""
        with self.database.transaction() as connection:
            snapshot, etag = self.load(connection, conference_id, operator_id)
            return self.describe(conference_id, snapshot, etag)

    def generate(self, conference_id: int, operator_id: int, expected_etag: str) -> AssignmentPlan:
        """生成并保存待确认方案，全部操作在同一事务完成。

        expected_etag来自get_plan，防止旧页面覆盖新方案或使用已变化的候选资料。
        有效论文的已发布任务固定，未发布任务重新生成，历史撤稿任务保留且不占容量。
        """
        with self.database.transaction() as connection:
            snapshot, etag = self.load(connection, conference_id, operator_id, generating=True)
            if expected_etag != etag:
                raise BusinessError('ASSIGNMENT_CONFLICT', '方案或分配依据已变化，请重新加载后生成', 409)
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
        """按数据库已保存任务计算缺额，避免把未保存的建议当成当前方案。"""
        matcher = AssignmentMatcher(conference_id, snapshot.target)
        counts = Counter(task.paper_id for task in snapshot.tasks)
        loads = Counter(task.reviewer_id for task in snapshot.tasks if not task.historical)
        shortages: list[AssignmentShortage] = []
        for paper in snapshot.papers:
            if not paper.eligible or counts[paper.id] >= snapshot.target:
                continue
            candidates = [reviewer for reviewer in snapshot.reviewers if reviewer.capacity > 0
                          and matcher.allowed(paper, reviewer) and matcher.score(paper, reviewer) > 0]
            assigned = {task.reviewer_id for task in snapshot.tasks if task.paper_id == paper.id}
            available = [reviewer for reviewer in candidates if reviewer.id not in assigned and loads[reviewer.id] < reviewer.capacity]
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
