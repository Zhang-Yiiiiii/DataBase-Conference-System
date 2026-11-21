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
        """检查给定配对的资格、回避、重复及容量，返回专家负担和论文人数。

        fixed是本次需要检查的全部有效任务；人工任务允许跨领域，原因由服务层检查。
        本方法只校验，不生成新任务，供自动生成、人工选择和发布共同使用。
        """
        paper_map = {paper.id: paper for paper in papers}
        reviewer_map = {reviewer.id: reviewer for reviewer in reviewers}
        if len(paper_map) != len(papers) or len(reviewer_map) != len(reviewers):
            raise ValueError('论文或审稿人编号重复')
        if any(reviewer.capacity < 0 for reviewer in reviewers):
            raise ValueError('审稿容量不能为负数')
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
            if loads[fixed_reviewer.id] > fixed_reviewer.capacity or counts[fixed_paper.id] > self.target:
                raise ValueError('已有任务超过容量或论文所需人数')
        return loads, counts

    def generate(self, papers: list[MatchingPaper], reviewers: list[MatchingReviewer],
                 fixed: tuple[Assignment, ...] = ()) -> MatchingResult:
        """生成待确认方案，返回完整分配和缺额，不修改传入的数据。

        papers/reviewers是本次会议的快照；fixed是全部仍占容量且不可改动的已有任务。
        调用方应包含fixed涉及的全部有效论文和审稿人；撤稿等历史任务不传入fixed。
        固定任务先占容量，允许保留原人工跨领域任务；自动新增只选择有关键词交集的人。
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
                reviewer_id = min(available, key=lambda rid: (-candidates[paper.id][rid], loads[rid], rid))
                pair = Assignment(paper.id, reviewer_id)
                assignments.append(pair)
                used.add(pair)
                loads[reviewer_id] += 1
                counts[paper.id] += 1
                added = True
            if not added:
                break

        shortages: list[AssignmentShortage] = []
        for paper in active:
            missing = self.target - counts[paper.id]
            if missing == 0:
                continue
            # 固定的跨领域任务同样计入已找到的不同审稿人。
            known = set(candidates[paper.id]) | {pair.reviewer_id for pair in fixed if pair.paper_id == paper.id}
            reason = ('没有可自动匹配的审稿人' if not candidates[paper.id] else
                      '符合条件的审稿人数不足' if len(known) < self.target else
                      '候选审稿人的剩余容量不足，需要管理员调整')
            shortages.append(AssignmentShortage(paper.id, missing, len(candidates[paper.id]), reason))
        return MatchingResult(tuple(assignments), tuple(shortages))
