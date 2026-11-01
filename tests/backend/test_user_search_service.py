import pytest

from app.core.errors import BusinessError
from app.modules.users.repository import UserRepository
from app.modules.users.service import ProfileService
from test_auth import TestEnvironment, environment


def test_search_users_pagination(environment: TestEnvironment) -> None:
    """验证关键词整理、跨页查询、总人数和无结果页面。"""
    app, _, database, _ = environment
    service = ProfileService(database, UserRepository(), app.state.file_service)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            ids: list[str] = []
            for email, name in [
                ("first@example.com", "Zhang 三"),
                ("zhang@example.com", None),
                ("last@example.com", "Zhang 四"),
            ]:
                cursor.execute(
                    "INSERT INTO users (email, password_hash, name) VALUES (%s, %s, %s) RETURNING id",
                    (email, "unused-test-hash", name),
                )
                row = cursor.fetchone()
                assert row is not None
                ids.append(str(row[0]))

    first = service.search_users("  ZHANG  ", page=1, page_size=2)
    assert [user.id for user in first.items] == ids[:2]
    assert (first.total, first.page, first.page_size) == (3, 1, 2)
    second = service.search_users("zhang", page=2, page_size=2)
    assert [user.id for user in second.items] == ids[2:]
    assert (second.total, second.page, second.page_size) == (3, 2, 2)
    beyond = service.search_users("zhang", page=3, page_size=2)
    assert beyond.items == [] and beyond.total == 3
    missing = service.search_users("不存在的关键词")
    assert missing.items == [] and missing.total == 0
    all_users = service.search_users("   ")
    assert len(all_users.items) == all_users.total == 4
    assert (all_users.page, all_users.page_size) == (1, 20)


def test_invalid_pagination(environment: TestEnvironment) -> None:
    app, _, database, _ = environment
    service = ProfileService(database, UserRepository(), app.state.file_service)
    for page, page_size in [(0, 20), (-1, 20), (1, 0), (1, -1), (1, 101)]:
        with pytest.raises(BusinessError) as caught:
            service.search_users(page=page, page_size=page_size)
        assert caught.value.code == "INVALID_PAGINATION"
        assert caught.value.status_code == 422
    assert service.search_users(page_size=100).page_size == 100
