from app.modules.users.repository import UserRepository
from app.modules.users.schemas import UserListResponse, UserOption
from test_auth import TestEnvironment, environment


def test_search_and_pagination(environment: TestEnvironment) -> None:
    """验证姓名或邮箱匹配、大小写、稳定分页及实际返回模型。"""
    _, _, database, _ = environment
    repository = UserRepository()
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            ids: list[int] = []
            for email, name in [
                ("first@example.com", "Zhang 三"),
                ("zhang@example.com", None),
                ("last@example.com", "Zhang O'Reilly"),
            ]:
                cursor.execute(
                    "INSERT INTO users (email, password_hash, name) VALUES (%s, %s, %s) RETURNING id",
                    (email, "unused-test-hash", name),
                )
                row = cursor.fetchone()
                assert row is not None
                ids.append(int(row[0]))
        first = repository.search(connection, "ZHANG", 2, 0)
        second = repository.search(connection, "zhang", 2, 2)
        assert all(isinstance(user, UserOption) for user in first + second)
        assert [user.id for user in first] == [str(value) for value in ids[:2]]
        assert [user.id for user in second] == [str(ids[2])]
        assert first[1].name is None
        assert repository.count(connection, "ZHANG") == 3
        assert repository.count(connection, "zhang") == 3
        assert repository.count(connection, "不存在的关键词") == 0
        assert repository.count(connection, "O'Reilly") == 1
        assert repository.count(connection, "") == 4
        # 同一个用户姓名与邮箱都匹配时，只统计一人
        with connection.cursor() as cursor:
            cursor.execute("UPDATE users SET name = %s WHERE id = %s", ("Zhang 四", ids[1]))
        assert repository.count(connection, "zhang") == 3
        assert repository.search(connection, "zhang", 2, 4) == []
        assert repository.search(connection, "不存在的关键词", 20, 0) == []
        assert [user.id for user in repository.search(connection, "O'Reilly", 20, 0)] == [str(ids[2])]


def test_exact_user_lookup(environment: TestEnvironment) -> None:
    """验证同名用户、字典字段访问、精确匹配及空查询结果。"""
    _, _, database, user_id = environment
    repository = UserRepository()
    name = "张 O'Reilly"
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE users SET name = %s WHERE id = %s", (name, user_id))
            cursor.execute(
                "INSERT INTO users (email, password_hash, name) VALUES (%s, %s, %s) RETURNING id",
                ("second@example.com", "unused-test-hash", name),
            )
            row = cursor.fetchone()
            assert row is not None
            second_id = int(row[0])
        users = repository.find_by_name(connection, name)
        assert {user["id"] for user in users} == {user_id, second_id}
        assert all(user["name"] == name for user in users)
        assert repository.find_by_name(connection, "张") == []
        assert repository.find_by_name(connection, "不存在的姓名") == []
        user = repository.find_by_email(connection, "second@example.com", for_update=True)
        assert user is not None and user["id"] == second_id
        assert repository.find_by_email(connection, "missing@example.com") is None
        response = UserListResponse(
            items=[UserOption(id=str(user["id"]), email=user["email"], name=user["name"])],
            total=1, page=1, page_size=20,
        )
        assert response.model_dump()["items"][0]["id"] == str(second_id)
