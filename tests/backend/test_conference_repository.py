import psycopg2
import pytest

from app.modules.conferences.repository import ConferenceRepository
from app.modules.conferences.schemas import ConferenceCreate
from test_auth import TestEnvironment, environment


def test_create_and_add_multiple_admins(environment: TestEnvironment) -> None:
    """创建未发布会议并添加两位管理员，提交后核对记录。"""
    _, _, database, user_id = environment
    repository = ConferenceRepository()
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO users (email, password_hash) VALUES (%s, %s) RETURNING id",
                ("second@example.com", "unused-test-hash"),
            )
            row = cursor.fetchone()
            assert row is not None
            second_id = int(row[0])
        data = ConferenceCreate(name="数据库 O'Reilly 会议", admin_user_ids=[user_id, second_id])
        conference_id = repository.create(connection, data)
        assert isinstance(conference_id, int)
        for admin_id in data.admin_user_ids:
            assert repository.add_admin(connection, conference_id, admin_id) == 1
        assert repository.is_admin(connection, conference_id, user_id) is True
        assert repository.is_admin(connection, conference_id, second_id) is True
        assert repository.is_admin(connection, conference_id, 9223372036854775807) is False
        other_conference_id = repository.create(connection, ConferenceCreate(name="其他会议", admin_user_ids=[second_id]))
        repository.add_admin(connection, other_conference_id, second_id)
        assert repository.is_admin(connection, other_conference_id, user_id) is False
        assert repository.is_admin(connection, 9223372036854775807, user_id) is False

    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT name, is_published FROM conferences WHERE id = %s", (conference_id,))
            assert cursor.fetchone() == (data.name, False)
            cursor.execute(
                "SELECT user_id FROM conference_admins WHERE conference_id = %s ORDER BY user_id",
                (conference_id,),
            )
            assert [row[0] for row in cursor.fetchall()] == sorted([user_id, second_id])


def test_invalid_admin_rolls_back_conference(environment: TestEnvironment) -> None:
    """第二位管理员不存在时，会议及已添加的第一位管理员一起回滚。"""
    _, _, database, user_id = environment
    repository = ConferenceRepository()
    data = ConferenceCreate(name="回滚验证会议", admin_user_ids=[user_id, 9223372036854775807])
    with pytest.raises(psycopg2.errors.ForeignKeyViolation):
        with database.transaction() as connection:
            conference_id = repository.create(connection, data)
            for admin_id in data.admin_user_ids:
                repository.add_admin(connection, conference_id, admin_id)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM conferences WHERE id = %s", (conference_id,))
            assert cursor.fetchone() == (0,)
            cursor.execute("SELECT count(*) FROM conference_admins WHERE conference_id = %s", (conference_id,))
            assert cursor.fetchone() == (0,)
