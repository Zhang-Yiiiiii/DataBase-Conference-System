import pytest
from pydantic import ValidationError

from app.modules.reviewers.schemas import ReviewerProfileUpdate


@pytest.mark.parametrize('data', [
    {'review_capacity': -1, 'keywords': []},
    {'review_capacity': 1.5, 'keywords': []},
    {'review_capacity': 1, 'keywords': [{'keyword_zh': '数据库', 'keyword_en': 'SQL'}, {'keyword_zh': '查询', 'keyword_en': ' sql '}]},
    {'review_capacity': 1, 'keywords': [{'keyword_zh': '中' * 34, 'keyword_en': 'SQL'}]},
    {'review_capacity': 1, 'keywords': [{'keyword_zh': '领域', 'keyword_en': str(i)} for i in range(101)]},
])
def test_invalid_profiles(data: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ReviewerProfileUpdate.model_validate(data)
