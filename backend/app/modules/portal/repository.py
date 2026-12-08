from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor

from app.modules.portal.schemas import (
    Organization,
    OrganizationInput,
    PublicConference,
    PublicConferenceItem,
)


class PortalRepository:
    def list_organizations(
        self,
        connection: DatabaseConnection,
        conference_id: int,
    ) -> list[Organization]:
        """按展示顺序读取conference_id的单位，connection由服务层传入。"""
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """
                SELECT
                    id,
                    name,
                    organization_type,
                    website_url,
                    display_order,
                    logo_file_id
                FROM conference_organizations
                WHERE conference_id = %s
                ORDER BY display_order, id
                """,
                (conference_id,),
            )
            rows = cursor.fetchall()

            # 将 BIGINT 编号统一转为字符串，避免前端精度丢失
            return [
                Organization.model_validate(
                    {
                        **row,
                        "id": str(row["id"]),
                        "logo_file_id": (
                            str(row["logo_file_id"])
                            if row["logo_file_id"] is not None
                            else None
                        ),
                    }
                )
                for row in rows
            ]

    def create_organization(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        data: OrganizationInput,
    ) -> None:
        """将单位资料和Logo关联写入指定会议，与会议版本更新共用事务。"""
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO conference_organizations (
                    conference_id,
                    name,
                    organization_type,
                    website_url,
                    display_order,
                    logo_file_id
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    conference_id,
                    data.name,
                    data.organization_type,
                    data.website_url,
                    data.display_order,
                    data.logo_file_id,
                ),
            )

    def update_organization(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        organization_id: int,
        data: OrganizationInput,
    ) -> bool:
        """更新本会议的单位资料及Logo关联，未匹配编号时返回False。"""
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE conference_organizations
                SET
                    name = %s,
                    organization_type = %s,
                    website_url = %s,
                    display_order = %s,
                    logo_file_id = %s
                WHERE conference_id = %s AND id = %s
                """,
                (
                    data.name,
                    data.organization_type,
                    data.website_url,
                    data.display_order,
                    data.logo_file_id,
                    conference_id,
                    organization_id,
                ),
            )
            return cursor.rowcount == 1

    def delete_organization(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        organization_id: int,
    ) -> bool:
        """删除本会议的单位展示记录，未匹配编号时返回False。"""
        with connection.cursor() as cursor:
            cursor.execute(
                """
                DELETE FROM conference_organizations
                WHERE conference_id = %s AND id = %s
                """,
                (conference_id, organization_id),
            )
            return cursor.rowcount == 1

    def touch_conference(
        self,
        connection: DatabaseConnection,
        conference_id: int,
    ) -> None:
        """单位内容改变后同步更新会议版本，由调用方提交事务。"""
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE conferences
                SET updated_at = clock_timestamp()
                WHERE id = %s
                """,
                (conference_id,),
            )

    def set_publication(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        is_published: bool,
    ) -> None:
        """更新公开状态，首次发布时间保留，供下架后的业务判断使用。"""
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE conferences
                SET
                    is_published = %s,
                    published_at = CASE
                        WHEN %s THEN COALESCE(published_at, clock_timestamp())
                        ELSE published_at
                    END,
                    updated_at = clock_timestamp()
                WHERE id = %s
                """,
                (is_published, is_published, conference_id),
            )

    def list_public(
        self,
        connection: DatabaseConnection,
        limit: int,
        offset: int,
    ) -> list[PublicConferenceItem]:
        """分页读取公开会议；limit为条数，offset为跳过数量。"""
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """
                SELECT
                    id,
                    name,
                    introduction,
                    venue,
                    starts_at,
                    ends_at,
                    submission_opens_at,
                    abstract_due_at,
                    paper_due_at
                FROM conferences
                WHERE is_published = TRUE
                ORDER BY id DESC
                LIMIT %s OFFSET %s
                """,
                (limit, offset),
            )
            return [
                PublicConferenceItem.model_validate({**row, "id": str(row["id"])})
                for row in cursor.fetchall()
            ]

    def count_public(self, connection: DatabaseConnection) -> int:
        """统计当前公开会议总数。"""
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM conferences
                WHERE is_published = TRUE
                """
            )
            row = cursor.fetchone()
            assert row is not None
            return int(row[0])

    def get_public(
        self,
        connection: DatabaseConnection,
        conference_id: int,
    ) -> PublicConference | None:
        """只读取已发布会议的公开字段，下架或不存在时返回None。"""
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """
                SELECT
                    id,
                    name,
                    introduction,
                    call_for_papers,
                    writing_requirements,
                    venue,
                    accommodation_info,
                    transport_info,
                    submission_opens_at,
                    abstract_due_at,
                    paper_due_at,
                    review_starts_at,
                    initial_review_due_at,
                    rebuttal_starts_at,
                    rebuttal_due_at,
                    reassessment_due_at,
                    decision_publish_at,
                    final_due_at,
                    registration_opens_at,
                    registration_due_at,
                    starts_at,
                    ends_at
                FROM conferences
                WHERE id = %s AND is_published = TRUE
                """,
                (conference_id,),
            )
            row = cursor.fetchone()
            return (
                None
                if row is None
                else PublicConference.model_validate({**row, "id": str(row["id"])})
            )
