"""提供论文与审稿人分配的关键词匹配、回避及容量算法。"""

from collections import Counter

from app.modules.assignments.types import Assignment, AssignmentShortage, MatchingPaper, MatchingReviewer, MatchingResult


def normalize_keywords(values: tuple[str, ...]) -> set[str]:
    """英文词去首尾空白、转小写并去重，与现有关键词保存规则一致。

    Args:
        values: 导入记录的原始列值。

    Returns:
        去除首尾空白、统一小写并去重后的非空英文关键词集合。
    """
    return {value.strip().lower() for value in values if value.strip()}


class AssignmentMatcher:
    """按候选稀缺程度及关键词匹配进行贪心分配，只处理内存数据。

    Attributes:
        conference_id: 目标会议的编号。
        target: 每篇论文计划分配的审稿人数。
    """

    def __init__(self, conference_id: int, reviewers_per_paper: int = 3) -> None:
        """初始化指定会议的评审匹配规则和目标人数。

        Args:
            conference_id: 目标会议的编号。
            reviewers_per_paper: 每篇论文计划分配的审稿人数。

        Raises:
            ValueError: 会议编号和每篇评审人数必须为正数。
        """
        if conference_id <= 0 or reviewers_per_paper <= 0:
            raise ValueError('会议编号和每篇评审人数必须为正数')
        self.conference_id = conference_id
        self.target = reviewers_per_paper

    def allowed(self, paper: MatchingPaper, reviewer: MatchingReviewer) -> bool:
        """判断论文和审稿人是否满足分配资格与回避要求。

        署名账号和规范化邮箱均参与回避检查，未注册作者也适用。容量由分配环节单独校验。

        Args:
            paper: 本次处理的论文及其业务状态。
            reviewer: 审稿人的账号资料和会议审稿身份。

        Returns:
            满足上述条件时返回 True，否则返回 False。
        """
        author_emails = {email.strip().lower() for email in paper.author_emails}
        return (paper.eligible and paper.conference_id == self.conference_id
                and reviewer.conference_id == self.conference_id
                and reviewer.id not in paper.author_user_ids
                and reviewer.email.strip().lower() not in author_emails
                and reviewer.id not in paper.conflict_reviewer_ids)

    @staticmethod
    def shared_keywords(paper: MatchingPaper, reviewer: MatchingReviewer) -> set[str]:
        """计算论文与专家共同的英文关键词，供打分和方案展示使用。

        Args:
            paper: 本次处理的论文及其业务状态。
            reviewer: 审稿人的账号资料和会议审稿身份。

        Returns:
            论文关键词和审稿人领域关键词规范化后的交集。
        """
        return normalize_keywords(paper.keywords) & normalize_keywords(reviewer.keywords)

    @staticmethod
    def score(paper: MatchingPaper, reviewer: MatchingReviewer) -> int:
        """共同英文关键词越多，自动分配时越优先。

        Args:
            paper: 本次处理的论文及其业务状态。
            reviewer: 审稿人的账号资料和会议审稿身份。

        Returns:
            双方规范化后共同关键词的个数。
        """
        return len(AssignmentMatcher.shared_keywords(paper, reviewer))

    def validate(self, papers: list[MatchingPaper], reviewers: list[MatchingReviewer],
                 fixed: tuple[Assignment, ...]) -> tuple[Counter[int], Counter[int]]:
        """校验整组论文与审稿人的配对，并统计任务负担。

        fixed 表示参与本次校验的全部有效任务，撤稿等历史任务不计入。人工跨领域配对仍须满足资格、回避和容量约束。

        Args:
            papers: 本次校验涉及的有效论文快照列表。
            reviewers: 本次校验涉及的审稿人快照列表。
            fixed: 待校验的全部有效任务配对（不包含撤稿等历史任务）。

        Returns:
            二元组，依次按审稿人、按论文统计当前的任务数量。

        Raises:
            ValueError: 论文或审稿人编号重复、审稿容量不能为负数、已有任务重复。
        """
        paper_map = {paper.id: paper for paper in papers}
        reviewer_map = {reviewer.id: reviewer for reviewer in reviewers}
        if len(paper_map) != len(papers) or len(reviewer_map) != len(reviewers):
            raise ValueError('论文或审稿人编号重复')
        if any(reviewer.capacity < 0 for reviewer in reviewers):
            raise ValueError('审稿容量不能为负数')
        # 排序并去重校验，确保后续遍历顺序确定且无重复配对
        assignments = sorted(fixed, key=lambda pair: (pair.paper_id, pair.reviewer_id))
        used = set(assignments)
        if len(used) != len(assignments):
            raise ValueError('已有任务重复')
        loads: Counter[int] = Counter()
        counts: Counter[int] = Counter()
        for pair in assignments:
            fixed_paper = paper_map.get(pair.paper_id)
            fixed_reviewer = reviewer_map.get(pair.reviewer_id)
            if fixed_paper is None or fixed_reviewer is None or not self.allowed(fixed_paper, fixed_reviewer):
                raise ValueError('已有任务的对象、资格或回避关系不合法')
            loads[fixed_reviewer.id] += 1
            counts[fixed_paper.id] += 1
            # 逐条累加后立即检查是否超过审稿人容量或单篇目标人数
            if loads[fixed_reviewer.id] > fixed_reviewer.capacity or counts[fixed_paper.id] > self.target:
                raise ValueError('已有任务超过容量或论文所需人数')
        return loads, counts

    def generate(self, papers: list[MatchingPaper], reviewers: list[MatchingReviewer],
                 fixed: tuple[Assignment, ...] = ()) -> MatchingResult:
        """根据候选稀缺程度和领域匹配生成待确认方案。

        fixed 表示必须保留的有效配对，并优先占用容量。自动分配仅使用有共同关键词的候选人。

        Args:
            papers: 本次会议的论文快照列表，须包含 fixed 涉及的全部有效论文。
            reviewers: 本次会议的审稿人快照列表，须包含 fixed 涉及的全部审稿人。
            fixed: 必须保留且仍占用容量的有效配对，历史任务不计入。

        Returns:
            包含完整分配配对（含 fixed 与自动新增）及各篇缺额诊断的 MatchingResult。

        Raises:
            ValueError: 固定配对存在重复、超出容量或违反资格和回避限制。
        """
        loads, counts = self.validate(papers, reviewers, fixed)
        reviewer_map = {reviewer.id: reviewer for reviewer in reviewers}
        assignments = sorted(fixed, key=lambda pair: (pair.paper_id, pair.reviewer_id))
        used = set(assignments)

        active = [paper for paper in papers if paper.eligible and paper.conference_id == self.conference_id]
        # 匹配分只计算一次；每轮变化的是任务数和剩余容量。
        candidates: dict[int, dict[int, int]] = {}
        for paper in active:
            candidates[paper.id] = {}
            for reviewer in reviewers:
                if reviewer.capacity > 0 and self.allowed(paper, reviewer):
                    score = self.score(paper, reviewer)
                    if score > 0:
                        candidates[paper.id][reviewer.id] = score

        # 候选少的论文优先，每轮每篇最多增加一位，编号用于稳定同分顺序。
        active.sort(key=lambda paper: (len(candidates[paper.id]), paper.id))
        for _ in range(self.target):
            added = False
            for paper in active:
                if counts[paper.id] >= self.target:
                    continue
                available = [reviewer_id for reviewer_id in candidates[paper.id]
                             if loads[reviewer_id] < reviewer_map[reviewer_id].capacity
                             and Assignment(paper.id, reviewer_id) not in used]
                if not available:
                    continue
                # 依次按匹配分降序、当前负载升序、审稿人编号升序选择最优候选
                reviewer_id = min(available, key=lambda rid: (-candidates[paper.id][rid], loads[rid], rid))
                pair = Assignment(paper.id, reviewer_id)
                assignments.append(pair)
                used.add(pair)
                loads[reviewer_id] += 1
                counts[paper.id] += 1
                added = True
            # 若整轮无任何论文能新增审稿人，说明剩余候选容量已耗尽，提前结束
            if not added:
                break

        shortages: list[AssignmentShortage] = []
        for paper in active:
            missing = self.target - counts[paper.id]
            if missing == 0:
                continue
            # 固定的跨领域任务同样计入已找到的不同审稿人。
            known = set(candidates[paper.id]) | {pair.reviewer_id for pair in fixed if pair.paper_id == paper.id}
            # 区分“无匹配候选 / 总候选不足 / 候选容量已满”三种缺额原因
            reason = ('没有可自动匹配的审稿人' if not candidates[paper.id] else
                      '符合条件的审稿人数不足' if len(known) < self.target else
                      '候选审稿人的剩余容量不足，需要管理员调整')
            shortages.append(AssignmentShortage(paper.id, missing, len(candidates[paper.id]), reason))
        return MatchingResult(tuple(assignments), tuple(shortages))
