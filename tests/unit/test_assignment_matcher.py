import random
from collections import Counter
from dataclasses import replace

import pytest

from app.modules.assignments.matcher import AssignmentMatcher
from app.modules.assignments.types import Assignment, MatchingPaper, MatchingReviewer


def reviewer(identifier: int, capacity: int = 2, keywords: tuple[str, ...] = ('database',)) -> MatchingReviewer:
    return MatchingReviewer(identifier, 1, f'r{identifier}@example.com', keywords, capacity)


def test_teaching_example() -> None:
    """两篇论文各需两人，本人回避后形成讲解中的四个任务。"""
    papers = [MatchingPaper(1, 1, ('database', 'index'), author_user_ids=frozenset({1})),
              MatchingPaper(2, 1, ('database', 'transaction'), author_user_ids=frozenset({2}))]
    reviewers = [reviewer(1, 1, ('database', 'index')), reviewer(2, 1, ('database', 'transaction')),
                 reviewer(3, 2, ('database', 'index', 'transaction'))]
    result = AssignmentMatcher(1, 2).generate(papers, reviewers)
    assert set(result.assignments) == {Assignment(1, 2), Assignment(1, 3), Assignment(2, 1), Assignment(2, 3)}
    assert not result.shortages


def test_identity_email_conflict_conference_and_eligibility() -> None:
    paper = MatchingPaper(1, 1, ('database',), author_emails=(' R1@EXAMPLE.COM ',),
                          author_user_ids=frozenset({2}), conflict_reviewer_ids=frozenset({3}))
    people = [reviewer(1), reviewer(2), reviewer(3), replace(reviewer(4), conference_id=2), reviewer(5)]
    result = AssignmentMatcher(1, 2).generate([paper, replace(paper, id=2, eligible=False), replace(paper, id=3, conference_id=2)], people)
    assert result.assignments == (Assignment(1, 5),)
    assert len(result.shortages) == 1 and result.shortages[0].missing == 1


def test_normalization_and_no_overlap() -> None:
    paper = MatchingPaper(1, 1, (' Database ', 'database', '', 'INDEX'))
    matcher = AssignmentMatcher(1, 1)
    assert matcher.score(paper, reviewer(1, keywords=('DATABASE', ' index '))) == 2
    result = matcher.generate([paper], [reviewer(1, keywords=('vision',))])
    assert not result.assignments and result.shortages[0].candidate_count == 0


def test_scarce_first_and_deterministic_ties() -> None:
    """先满足只有一位候选的论文，输入顺序变化不改变结果。"""
    papers = [MatchingPaper(1, 1, ('x', 'y')), MatchingPaper(2, 1, ('x',))]
    people = [reviewer(1, 1, ('x',)), reviewer(2, 1, ('y',))]
    matcher = AssignmentMatcher(1, 1)
    result = matcher.generate(papers, people)
    assert result.assignments == (Assignment(2, 1), Assignment(1, 2))
    assert matcher.generate(papers[::-1], people[::-1]) == result
    equal = matcher.generate([MatchingPaper(1, 1, ('database',)), MatchingPaper(2, 1, ('database',))], [reviewer(2), reviewer(1)])
    assert equal.assignments == (Assignment(1, 1), Assignment(2, 2))


def test_fixed_tasks_keep_capacity_and_manual_match() -> None:
    """保留已有跨领域任务，新增任务仍要求关键词匹配。"""
    papers = [MatchingPaper(1, 1, ('database',)), MatchingPaper(2, 1, ('database',))]
    fixed = (Assignment(1, 1),)
    result = AssignmentMatcher(1, 2).generate(papers, [reviewer(1, 1, ('vision',)), reviewer(2, 1)], fixed)
    assert fixed[0] in result.assignments
    assert Counter(pair.reviewer_id for pair in result.assignments)[1] == 1
    assert sum(item.missing for item in result.shortages) == 2


@pytest.mark.parametrize('fixed', [(Assignment(1, 1), Assignment(1, 1)), (Assignment(999, 1),), (Assignment(1, 999),)])
def test_invalid_fixed_tasks(fixed: tuple[Assignment, ...]) -> None:
    with pytest.raises(ValueError):
        AssignmentMatcher(1).generate([MatchingPaper(1, 1, ('database',))], [reviewer(1)], fixed)


def test_capacity_zero_and_invalid_input() -> None:
    paper = MatchingPaper(1, 1, ('database',))
    matcher = AssignmentMatcher(1, 1)
    assert not matcher.generate([paper], [reviewer(1, 0)]).assignments
    for papers, people, fixed in [([paper, paper], [reviewer(1)], ()), ([paper], [reviewer(1), reviewer(1)], ()),
                                  ([paper], [reviewer(1, -1)], ()), ([paper], [reviewer(1, 0)], (Assignment(1, 1),)),
                                  ([replace(paper, author_user_ids=frozenset({1}))], [reviewer(1)], (Assignment(1, 1),))]:
        with pytest.raises(ValueError):
            matcher.generate(papers, people, fixed)
    with pytest.raises(ValueError):
        AssignmentMatcher(1, 0)


def test_random_constraints_and_input_preservation() -> None:
    """固定随机种子验证多种容量与回避组合，不依赖某一组预设分配结果。"""
    rng = random.Random(20261101)
    words = ('database', 'index', 'transaction', 'vision')
    for _ in range(100):
        papers = [MatchingPaper(i, 1, tuple(rng.sample(words, rng.randint(1, 4))),
                                conflict_reviewer_ids=frozenset({rng.randint(1, 6)})) for i in range(1, 8)]
        people = [reviewer(i, rng.randint(0, 5), tuple(rng.sample(words, rng.randint(1, 4)))) for i in range(1, 7)]
        before = (papers[:], people[:])
        matcher = AssignmentMatcher(1, 3)
        result = matcher.generate(papers, people)
        assert (papers, people) == before
        assert result == matcher.generate(papers[::-1], people[::-1])
        loads = Counter(pair.reviewer_id for pair in result.assignments)
        counts = Counter(pair.paper_id for pair in result.assignments)
        assert len(set(result.assignments)) == len(result.assignments)
        for pair in result.assignments:
            assert matcher.allowed(papers[pair.paper_id-1], people[pair.reviewer_id-1])
            assert matcher.score(papers[pair.paper_id-1], people[pair.reviewer_id-1]) > 0
        assert all(loads[person.id] <= person.capacity for person in people)
        assert all(counts[paper.id] <= 3 for paper in papers)
        assert sum(item.missing for item in result.shortages) + len(result.assignments) == 3 * len(papers)
