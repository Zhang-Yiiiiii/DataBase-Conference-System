"""提供文件管理的数据库查询及写入。"""

from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor

from app.modules.files.schemas import FileRecord


class FileRepository:
    """访问文件管理所需的数据库记录。"""
    def can_read_photo(
        self,
        connection: DatabaseConnection,
        file_id: int,
        user_id: int | None,
    ) -> bool:
        """本人及所属会议管理员可查看专家照片，公开展示仍由报告发布条件控制。

        Args:
            connection: 调用方当前的数据库连接。
            file_id: 关联的上传文件编号。
            user_id: 目标用户账号的编号。

        Returns:
            满足上述条件时返回 True，否则返回 False。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT 1
                FROM users u
                WHERE u.photo_file_id = %s
                  AND (
                      u.id = %s
                      OR EXISTS (
                          SELECT 1
                          FROM conference_admins a
                          WHERE a.user_id = %s
                            AND (
                                EXISTS (
                                    SELECT 1
                                    FROM conference_guests g
                                    WHERE g.conference_id = a.conference_id
                                      AND g.user_id = u.id
                                )
                                OR EXISTS (
                                    SELECT 1
                                    FROM conference_reviewers r
                                    WHERE r.conference_id = a.conference_id
                                      AND r.user_id = u.id
                                )
                            )
                      )
                  )
                """,
                (file_id, user_id, user_id),
            )
            return cursor.fetchone() is not None

    def create(
        self,
        connection: DatabaseConnection,
        name: str,
        key: str,
        file_type: str,
        size: int,
        user_id: int,
    ) -> int:
        """保存上传记录并设为一天后可清理，返回编号。

        Args:
            connection: 调用方当前的数据库连接。
            name: 展示在页面上的名称。
            key: 服务器生成的文件内部存储标识。
            file_type: 经过校验的实际文件类型。
            size: 上传文件的实际长度，以字节为单位。
            user_id: 目标用户账号的编号。

        Returns:
            所创建记录的内部编号。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO files (
                    original_name,
                    storage_key,
                    file_type,
                    size_bytes,
                    uploaded_by,
                    cleanup_after
                )
                VALUES (%s, %s, %s, %s, %s, clock_timestamp() + INTERVAL '24 hours')
                RETURNING id
                """,
                (name, key, file_type, size, user_id),
            )
            row = cursor.fetchone()
            assert row is not None
            return int(row[0])

    def find(
        self,
        connection: DatabaseConnection,
        file_id: int,
        for_update: bool = False,
    ) -> FileRecord | None:
        """查询指定上传文件的归属、存储位置和清理状态。

        for_update 为 True 时供关联文件或清理任务在当前事务内独占修改记录。

        Args:
            connection: 调用方当前的数据库连接。
            file_id: 关联的上传文件编号。
            for_update: True 时保留该记录的写锁至当前事务结束。

        Returns:
            文件的上传归属、磁盘定位标识和清理信息。文件不存在时返回 None。
        """
        query = """
            SELECT id,
                   original_name,
                   storage_key,
                   file_type,
                   size_bytes,
                   uploaded_by,
                   cleanup_after
            FROM files
            WHERE id = %s
        """
        if for_update:
            query += ' FOR UPDATE'  # 关联绑定或过期清理时加行锁防止竞态

        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(query, (file_id,))
            row = cursor.fetchone()
            return FileRecord.model_validate(row) if row is not None else None

    def has_references(
        self,
        connection: DatabaseConnection,
        file_id: int,
        exclude_organization_id: int = 0,
        exclude_paper_id: int = 0,
        exclude_final_id: int = 0,
        exclude_talk_id: int = 0,
        exclude_announcement_id: int = 0,
        exclude_resource_id: int = 0,
    ) -> bool:
        """检查所有已有业务表的文件引用。

        Args:
            connection: 调用方当前的数据库连接。
            file_id: 关联的上传文件编号。
            exclude_organization_id: 更换会标时需要排除的单位旧引用。
            exclude_paper_id: 修改原稿时需要排除的原稿旧引用。
            exclude_final_id: 更新定稿时需要排除的现有定稿引用。
            exclude_talk_id: 更换讲稿时需要排除的报告旧引用。
            exclude_announcement_id: 更新公告时需要排除的现有公告引用。
            exclude_resource_id: 更换会议资料时需要排除的旧资料引用。

        Returns:
            满足上述条件时返回 True，否则返回 False。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT 1
                FROM users
                WHERE photo_file_id = %s
                UNION ALL
                SELECT 1
                FROM papers
                WHERE body_file_id = %s AND id <> %s
                UNION ALL
                SELECT 1
                FROM final_submissions
                WHERE body_file_id = %s AND paper_id <> %s
                UNION ALL
                SELECT 1
                FROM paper_attachments
                WHERE file_id = %s AND paper_id <> %s
                UNION ALL
                SELECT 1
                FROM final_attachments
                WHERE file_id = %s AND paper_id <> %s
                UNION ALL
                SELECT 1
                FROM conference_talks
                WHERE slides_file_id = %s AND id <> %s
                UNION ALL
                SELECT 1
                FROM conference_announcements
                WHERE pdf_file_id = %s AND id <> %s
                UNION ALL
                SELECT 1
                FROM conference_resources
                WHERE file_id = %s AND id <> %s
                UNION ALL
                SELECT 1
                FROM conference_organizations
                WHERE logo_file_id = %s AND id <> %s
                LIMIT 1
                """,
                (
                    file_id,
                    file_id,
                    exclude_paper_id,
                    file_id,
                    exclude_final_id,
                    file_id,
                    exclude_paper_id,
                    file_id,
                    exclude_final_id,
                    file_id,
                    exclude_talk_id,
                    file_id,
                    exclude_announcement_id,
                    file_id,
                    exclude_resource_id,
                    file_id,
                    exclude_organization_id,
                ),
            )
            return cursor.fetchone() is not None

    def can_read_talk_file(
        self,
        connection: DatabaseConnection,
        file_id: int,
        user_id: int | None,
    ) -> bool:
        """讲稿按会议管理身份或完整公开条件读取，公开报告中的嘉宾照片供访客展示。

        Args:
            connection: 调用方当前的数据库连接。
            file_id: 关联的上传文件编号。
            user_id: 目标用户账号的编号。

        Returns:
            满足上述条件时返回 True，否则返回 False。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT 1
                FROM conference_talks t
                JOIN conferences c ON c.id = t.conference_id
                JOIN conference_topics p ON p.id = t.topic_id
                JOIN users u ON u.id = t.speaker_id
                WHERE (
                    t.slides_file_id = %s
                    AND (
                        EXISTS (
                            SELECT 1
                            FROM conference_admins a
                            WHERE a.conference_id = c.id
                              AND a.user_id = %s
                        )
                        OR (
                            c.is_published
                            AND p.is_published
                            AND t.is_published
                            AND t.slides_public
                        )
                    )
                )
                   OR (
                       u.photo_file_id = %s
                       AND c.is_published
                       AND p.is_published
                       AND t.is_published
                   )
                LIMIT 1
                """,
                (file_id, user_id, file_id),
            )
            return cursor.fetchone() is not None

    def can_read_final_file(
        self,
        connection: DatabaseConnection,
        file_id: int,
        user_id: int | None,
    ) -> bool:
        """定稿文件仅向提交人和所属会议管理员开放，审稿身份不授予定稿权限。

        Args:
            connection: 调用方当前的数据库连接。
            file_id: 关联的上传文件编号。
            user_id: 目标用户账号的编号。

        Returns:
            满足上述条件时返回 True，否则返回 False。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT 1
                FROM final_submissions f
                JOIN papers p ON p.id = f.paper_id
                WHERE p.deleted_at IS NULL
                  AND (
                      f.body_file_id = %s
                      OR EXISTS (
                          SELECT 1
                          FROM final_attachments a
                          WHERE a.paper_id = p.id
                            AND a.file_id = %s
                      )
                  )
                  AND (
                      p.submitter_id = %s
                      OR EXISTS (
                          SELECT 1
                          FROM conference_admins ca
                          WHERE ca.conference_id = p.conference_id
                            AND ca.user_id = %s
                      )
                  )
                LIMIT 1
                """,
                (file_id, file_id, user_id, user_id),
            )
            return cursor.fetchone() is not None

    def can_read_paper_file(
        self,
        connection: DatabaseConnection,
        file_id: int,
        user_id: int | None,
    ) -> bool:
        """原稿仅向提交人、所属会议管理员及已发布且开始评审的任务审稿人开放。

        Args:
            connection: 调用方当前的数据库连接。
            file_id: 关联的上传文件编号。
            user_id: 目标用户账号的编号。

        Returns:
            满足上述条件时返回 True，否则返回 False。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT 1
                FROM papers p
                JOIN conferences c ON c.id = p.conference_id
                WHERE p.deleted_at IS NULL
                  AND (
                      p.body_file_id = %s
                      OR EXISTS (
                          SELECT 1
                          FROM paper_attachments a
                          WHERE a.paper_id = p.id
                            AND a.file_id = %s
                      )
                  )
                  AND (
                      p.submitter_id = %s
                      OR EXISTS (
                          SELECT 1
                          FROM conference_admins ca
                          WHERE ca.conference_id = p.conference_id
                            AND ca.user_id = %s
                      )
                      OR (
                          p.withdrawn_at IS NULL
                          AND p.exited_at IS NULL
                          AND c.review_starts_at <= clock_timestamp()
                          AND EXISTS (
                              SELECT 1
                              FROM review_tasks t
                              WHERE t.paper_id = p.id
                                AND t.reviewer_id = %s
                                AND t.published_at <= clock_timestamp()
                          )
                      )
                  )
                LIMIT 1
                """,
                (file_id, file_id, user_id, user_id, user_id),
            )
            return cursor.fetchone() is not None

    def needs_anonymous_name(
        self,
        connection: DatabaseConnection,
        file_id: int,
        user_id: int | None,
    ) -> bool:
        """检查是否以审稿身份读取论文文件，提交人和会议管理员保留原文件名。

        Args:
            connection: 调用方当前的数据库连接。
            file_id: 关联的上传文件编号。
            user_id: 目标用户账号的编号。

        Returns:
            满足上述条件时返回 True，否则返回 False。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT 1
                FROM papers p
                WHERE (
                    p.body_file_id = %s
                    OR EXISTS (
                        SELECT 1
                        FROM paper_attachments a
                        WHERE a.paper_id = p.id
                          AND a.file_id = %s
                    )
                )
                  AND p.submitter_id <> %s
                  AND NOT EXISTS (
                      SELECT 1
                      FROM conference_admins ca
                      WHERE ca.conference_id = p.conference_id
                        AND ca.user_id = %s
                  )
                LIMIT 1
                """,
                (file_id, file_id, user_id, user_id),
            )
            return cursor.fetchone() is not None

    def can_read_logo(
        self,
        connection: DatabaseConnection,
        file_id: int,
        user_id: int | None,
    ) -> bool:
        """检查访客或会议管理员是否可以读取单位标志。

        Args:
            connection: 调用方当前的数据库连接。
            file_id: 关联的上传文件编号。
            user_id: 目标用户账号的编号。

        Returns:
            满足上述条件时返回 True，否则返回 False。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT 1
                FROM conference_organizations AS o
                JOIN conferences AS c ON c.id = o.conference_id
                WHERE o.logo_file_id = %s
                  AND (
                      c.is_published = TRUE
                      OR EXISTS (
                          SELECT 1
                          FROM conference_admins AS ca
                          WHERE ca.conference_id = c.id
                            AND ca.user_id = %s
                      )
                  )
                LIMIT 1
                """,
                (file_id, user_id),
            )
            return cursor.fetchone() is not None

    def keep(self, connection: DatabaseConnection, file_id: int) -> None:
        """保留已被业务记录引用的文件并取消清理计划。

        Args:
            connection: 调用方当前的数据库连接。
            file_id: 关联的上传文件编号。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE files
                SET cleanup_after = NULL,
                    cleanup_attempts = 0,
                    last_cleanup_error = NULL
                WHERE id = %s
                """,
                (file_id,),
            )

    def schedule_cleanup(self, connection: DatabaseConnection, file_id: int) -> None:
        """文件解除关联后延迟一天清理，清理时仍需再次检查引用。

        Args:
            connection: 调用方当前的数据库连接。
            file_id: 关联的上传文件编号。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE files
                SET cleanup_after = clock_timestamp() + INTERVAL '24 hours'
                WHERE id = %s
                """,
                (file_id,),
            )

    def expired_ids(self, connection: DatabaseConnection, limit: int) -> list[int]:
        """查询到达预定清理时间的文件编号供后台处理。

        Args:
            connection: 调用方当前的数据库连接。
            limit: 最多返回或处理的记录数。

        Returns:
            已过清理等待时间的文件编号，供实际删除前重新核验。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id
                FROM files
                WHERE cleanup_after <= clock_timestamp()
                ORDER BY id
                LIMIT %s
                """,
                (limit,),
            )
            return [int(row[0]) for row in cursor.fetchall()]

    def delete(self, connection: DatabaseConnection, file_id: int) -> None:
        """物理文件删除成功后移除元数据，外键继续保护业务引用。

        Args:
            connection: 调用方当前的数据库连接。
            file_id: 关联的上传文件编号。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                DELETE FROM files
                WHERE id = %s
                """,
                (file_id,),
            )

    def record_cleanup_error(
        self,
        connection: DatabaseConnection,
        file_id: int,
    ) -> None:
        """清理失败记录次数并延迟重试，避免把本机路径写入错误信息。

        Args:
            connection: 调用方当前的数据库连接。
            file_id: 关联的上传文件编号。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE files
                SET cleanup_attempts = cleanup_attempts + 1,
                    last_cleanup_error = '文件删除失败',
                    cleanup_after = clock_timestamp() + INTERVAL '1 hour'
                WHERE id = %s
                """,
                (file_id,),
            )

    def can_read_portal_file(
        self,
        connection: DatabaseConnection,
        file_id: int,
        user_id: int | None,
    ) -> bool:
        """判断公开资料和已生效公告的附件能否访问。

        Args:
            connection: 调用方当前的数据库连接。
            file_id: 关联的上传文件编号。
            user_id: 目标用户账号的编号。

        Returns:
            满足上述条件时返回 True，否则返回 False。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT 1
                FROM conference_resources r
                JOIN conferences c ON c.id = r.conference_id
                WHERE r.file_id = %s
                  AND (
                      (c.is_published AND r.is_published)
                      OR EXISTS (
                          SELECT 1
                          FROM conference_admins a
                          WHERE a.conference_id = c.id
                            AND a.user_id = %s
                      )
                  )
                UNION ALL
                SELECT 1
                FROM conference_announcements r
                JOIN conferences c ON c.id = r.conference_id
                WHERE r.pdf_file_id = %s
                  AND (
                      (
                          c.is_published
                          AND r.is_published
                          AND r.valid_from <= clock_timestamp()
                      )
                      OR EXISTS (
                          SELECT 1
                          FROM conference_admins a
                          WHERE a.conference_id = c.id
                            AND a.user_id = %s
                      )
                  )
                LIMIT 1
                """,
                (file_id, user_id, file_id, user_id),
            )
            return cursor.fetchone() is not None
