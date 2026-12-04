from collections import Counter

from app.modules.assignments.types import Assignment, AssignmentShortage, MatchingPaper, MatchingReviewer, MatchingResult


def normalize_keywords(values: tuple[str, ...]) -> set[str]:
    """英文词去首尾空白、转小写并去重，与现有关键词保存规则一致。"""
    return {value.strip().lower() for value in values if value.strip()}


class AssignmentMatcher:
    """按候选稀缺程度及关键词匹配进行贪心分配，只处理内存数据。"""

    def __init__(self, conference_id: int, reviewers_per_paper: int = 3) -> None:
        """conference_id限定本次会议，reviewers_per_paper是每篇所需人数。"""
        if conference_id <= 0 or reviewers_per_paper <= 0:
            raise ValueError('会议编号和每篇评审人数必须为正数')
        self.conference_id = conference_id
        self.target = reviewers_per_paper

    def allowed(self, paper: MatchingPaper, reviewer: MatchingReviewer) -> bool:
        """检查资格、会议归属及本人/人工回避；容量在每次选择时单独检查。

        作者既按账号编号检查，也按全部署名邮箱检查，未注册作者也参与回避。
        """
        author_emails = {email.strip().lower() for email in paper.author_emails}
        return (paper.eligible and paper.conference_id == self.conference_id
                and reviewer.conference_id == self.conference_id
                and reviewer.id not in paper.author_user_ids
                and reviewer.email.strip().lower() not in author_emails
                and reviewer.id not in paper.conflict_reviewer_ids)

    @staticmethod
    def shared_keywords(paper: MatchingPaper, reviewer: MatchingReviewer) -> set[str]:
        """计算论文与专家共同的英文关键词，供打分和方案展示使用。"""
        return normalize_keywords(paper.keywords) & normalize_keywords(reviewer.keywords)

    @staticmethod
    def score(paper: MatchingPaper, reviewer: MatchingReviewer) -> int:
        """共同英文关键词越多，自动分配时越优先。"""
        return len(AssignmentMatcher.shared_keywords(paper, reviewer))

    def validate(self, papers: list[MatchingPaper], reviewers: list[MatchingReviewer],
                 fixed: tuple[Assignment, ...]) -> tuple[Counter[int], Counter[int]]:
        """校验给定评审配对的合法性，并统计审稿人负担与论文已分配人数。

        仅执行校验，不生成新任务；人工跨领域任务允许通过，原因由服务层检查。

        Args:
            papers: 本次校验涉及的有效论文快照列表。
            reviewers: 本次校验涉及的审稿人快照列表。
            fixed: 待校验的全部有效任务配对（不包含撤稿等历史任务）。

        Returns:
            二元组 (loads, counts)：
                - loads: 审稿人当前负担，映射为 {reviewer_id: 已分配任务数}。
                - counts: 论文当前人数，映射为 {paper_id: 已分配审稿人数}。

        Raises:
            ValueError: 编号重复、容量为负，或配对违反资格、回避、重复及容量上限时抛出。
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
        """按稀缺优先与关键词匹配生成待确认评审分配方案（不修改入参）。

        固定任务优先占用容量并允许保留跨领域配对；自动新增仅选择有关键词交集的审稿人。

        Args:
            papers: 本次会议的论文快照列表，须包含 fixed 涉及的全部有效论文。
            reviewers: 本次会议的审稿人快照列表，须包含 fixed 涉及的全部审稿人。
            fixed: 已发布且不可变动的有效任务配对（撤稿等历史任务不传入）。

        Returns:
            包含完整分配配对（含 fixed 与自动新增）及各篇缺额诊断的 MatchingResult。

        Raises:
            ValueError: 入参编号重复、容量为负，或 fixed 违反回避/容量约束时抛出。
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
