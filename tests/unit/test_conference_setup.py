import pytest
from pydantic import ValidationError

from app.modules.conferences.schemas import ConferenceCreate


def test_create_input() -> None:
    data = ConferenceCreate.model_validate({"name": "  数据库学术会议  ", "admin_user_ids": ["1", 2]})
    assert data.name == "数据库学术会议"
    assert data.admin_user_ids == [1, 2]


@pytest.mark.parametrize("body", [
    {"name": "   ", "admin_user_ids": [1]},
    {"name": "会" * 201, "admin_user_ids": [1]},
    {"name": "会议", "admin_user_ids": []},
    {"name": "会议", "admin_user_ids": [1, "1"]},
    {"name": "会议", "admin_user_ids": [True]},
    {"name": "会议", "admin_user_ids": [1.5]},
    {"name": "会议", "admin_user_ids": [0]},
    {"name": "会议", "admin_user_ids": [9223372036854775808]},
    {"name": "会议", "admin_user_ids": [1], "is_published": True},
])
def test_invalid_create_input(body: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ConferenceCreate.model_validate(body)
