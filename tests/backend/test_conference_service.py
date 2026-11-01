import psycopg2
import pytest
from pydantic import ValidationError

from app.core.errors import BusinessError
from app.modules.conferences.repository import ConferenceRepository
from app.modules.conferences.schemas import ConferenceCreate
from app.modules.conferences.service import ConferenceService
from app.modules.users.repository import UserRepository
from test_auth import TestEnvironment, environment


def test_service_creates_conference_with_admins(environment: TestEnvironment) -> None:
    """验证服务层共用一个事务，且返回前已经保存会议与两位管理员。"""
    _, _, database, user_id = environment
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO users (email, password_hash) VALUES (%s, %s) RETURNING id",
                ("second@example.com", "unused-test-hash"),
            )
            row = cursor.fetchone()
            assert row is not None
            second_id = int(row[0])
    service = ConferenceService(database, ConferenceRepository(), UserRepository())
    data = ConferenceCreate(name="服务层验证会议", admin_user_ids=[user_id, second_id])
    conference_id = service.create_conference(data)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT name, is_published FROM conferences WHERE id = %s", (conference_id,))
            assert cursor.fetchone() == (data.name, False)
            cursor.execute("SELECT user_id FROM conference_admins WHERE conference_id = %s ORDER BY user_id", (conference_id,))
            assert cursor.fetchall() == [(value,) for value in sorted(data.admin_user_ids)]


def test_require_admin(environment: TestEnvironment) -> None:
    """本会议管理员通过检查，无关联用户和不存在的会议返回权限错误。"""
    _, _, database, user_id = environment
    service = ConferenceService(database, ConferenceRepository(), UserRepository())
    conference_id = service.create_conference(ConferenceCreate(name="权限检查会议", admin_user_ids=[user_id]))
    with database.transaction() as connection:
        service.require_admin(connection, conference_id, user_id)
        for target_id, actor_id in [
            (conference_id, 9223372036854775807),
            (9223372036854775807, user_id),
        ]:
            with pytest.raises(BusinessError) as caught:
                service.require_admin(connection, target_id, actor_id)
            assert caught.value.code == "CONFERENCE_ADMIN_REQUIRED"
            assert caught.value.status_code == 403


def test_missing_admin_rolls_back_created_conference(environment: TestEnvironment) -> None:
    _, _, database, user_id = environment
    service = ConferenceService(database, ConferenceRepository(), UserRepository())
    data = ConferenceCreate(name="管理员不存在", admin_user_ids=[user_id, 9223372036854775807])
    with pytest.raises(BusinessError) as caught:
        service.create_conference(data)
    assert caught.value.code == "ADMIN_USER_NOT_FOUND"
    assert caught.value.status_code == 422
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM conferences")
            assert cursor.fetchone() == (0,)
            cursor.execute("SELECT count(*) FROM conference_admins")
            assert cursor.fetchone() == (0,)


def test_insert_failure_rolls_back_all_records(environment: TestEnvironment) -> None:
    """模拟内部重复编号导致第二次插入失败，检查第一条关联也回滚。"""
    _, _, database, user_id = environment
    service = ConferenceService(database, ConferenceRepository(), UserRepository())
    # 请求模型会拒绝重复编号，此处绕过输入校验以验证事务本身
    data = ConferenceCreate.model_construct(name="插入失败回滚", admin_user_ids=[user_id, user_id])
    with pytest.raises(psycopg2.errors.UniqueViolation):
        service.create_conference(data)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM conferences")
            assert cursor.fetchone() == (0,)
            cursor.execute("SELECT count(*) FROM conference_admins")
            assert cursor.fetchone() == (0,)


def test_empty_admins_raise_business_error(environment: TestEnvironment) -> None:
    _, _, database, _ = environment
    service = ConferenceService(database, ConferenceRepository(), UserRepository())
    data = ConferenceCreate.model_construct(name="无管理员", admin_user_ids=[])
    with pytest.raises(BusinessError) as caught:
        service.create_conference(data)
    assert caught.value.code == "ADMIN_REQUIRED"
    assert caught.value.message == "会议至少需要一个管理员"
    assert caught.value.status_code == 422


def test_conference_name_character_limit(environment: TestEnvironment) -> None:
    """200个中文字符可保存，201个字符在模型和数据库两层均被拒绝。"""
    _, _, database, user_id = environment
    service = ConferenceService(database, ConferenceRepository(), UserRepository())
    data = ConferenceCreate(name="会" * 200, admin_user_ids=[user_id])
    conference_id = service.create_conference(data)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT name FROM conferences WHERE id = %s", (conference_id,))
            assert cursor.fetchone() == (data.name,)

    with pytest.raises(ValidationError):
        ConferenceCreate(name="会" * 201, admin_user_ids=[user_id])
    with pytest.raises(psycopg2.errors.StringDataRightTruncation):
        with database.transaction() as connection:
            with connection.cursor() as cursor:
                cursor.execute("INSERT INTO conferences (name) VALUES (%s)", ("会" * 201,))
