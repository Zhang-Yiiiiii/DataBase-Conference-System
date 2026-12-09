"""提供论文投稿的数据库查询及写入。"""

from datetime import datetime

from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor

from app.modules.papers.schemas import (
    PaperAffiliation,
    PaperAffiliationInput,
    PaperAuthor,
    PaperAuthorInput,
    PaperCreate,
    PaperDetail,
    PaperKeywordInput,
    PaperListItem,
    PaperMilestone,
    PaperUpdate,
)


class PaperRepository:
    """论文登记的数据写入，所有方法共用服务层传入的事务连接。"""

    def effective_decision_time(
        self,
        connection: DatabaseConnection,
        paper_id: int,
    ) -> datetime | None:
        """撤稿窗口采用单篇例外结果时间，与结果发布服务保持一致。

        Args:
            connection: 调用方当前的数据库连接。
            paper_id: 目标论文的编号。

        Returns:
            单篇结果的有效发布时间，论文不存在或未配置时返回 None。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT COALESCE(p.special_decision_publish_at, c.decision_publish_at)
                FROM papers p
                JOIN conferences c ON c.id = p.conference_id
                WHERE p.id = %s
                """,
                (paper_id,),
            )
            row = cursor.fetchone()
            result: datetime | None = row[0] if row else None
            return result

    def decision_published(
        self,
        connection: DatabaseConnection,
        paper_id: int,
    ) -> bool:
        """检查该论文是否已有实际发布的决定。

        Args:
            connection: 调用方当前的数据库连接。
            paper_id: 目标论文的编号。

        Returns:
            满足上述条件时返回 True，否则返回 False。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT 1
                FROM paper_decisions
                WHERE paper_id = %s
                  AND published_at IS NOT NULL
                """,
                (paper_id,),
            )
            return cursor.fetchone() is not None

    def close_paper(
        self,
        connection: DatabaseConnection,
        paper_id: int,
        reason: str | None,
    ) -> None:
        """记录论文已删除或已撤稿的状态及相应时间。

        reason 为 None 时记录删除，否则保存撤稿原因并保留原稿与任务。

        Args:
            connection: 调用方当前的数据库连接。
            paper_id: 目标论文的编号。
            reason: 产生当前业务状态或执行操作的具体原因。
        """
        with connection.cursor() as cursor:
            if reason is None:
                # 逻辑删除：解除附件与正文文件引用，同时置为无送审资格
                cursor.execute(
                    """
                    DELETE FROM paper_attachments
                    WHERE paper_id = %s
                    """,
                    (paper_id,),
                )
                cursor.execute(
                    """
                    UPDATE papers
                    SET deleted_at = clock_timestamp(),
                        body_file_id = NULL,
                        eligibility = 'ineligible',
                        eligibility_checked_at = clock_timestamp(),
                        updated_at = clock_timestamp()
                    WHERE id = %s
                    """,
                    (paper_id,),
                )
            else:
                # 撤稿：保留正文与附件记录，仅写入撤稿原因及时间
                cursor.execute(
                    """
                    UPDATE papers
                    SET withdrawn_at = clock_timestamp(),
                        withdrawal_reason = %s,
                        eligibility = 'ineligible',
                        eligibility_checked_at = clock_timestamp(),
                        updated_at = clock_timestamp()
                    WHERE id = %s
                    """,
                    (reason, paper_id),
                )

    def due_conferences(
        self,
        connection: DatabaseConnection,
        user_id: int | None = None,
    ) -> list[int]:
        """查询正文已截止且还有论文待判定的会议。

        传入 user_id 时仅查询该用户投稿过的会议。

        Args:
            connection: 调用方当前的数据库连接。
            user_id: 目标用户账号的编号。

        Returns:
            符合业务查询条件的记录列表，无匹配时返回空列表。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT DISTINCT c.id
                FROM conferences c
                JOIN papers p ON p.conference_id = c.id
                WHERE c.paper_due_at <= clock_timestamp()
                  AND p.eligibility = 'pending'
                  AND p.deleted_at IS NULL
                  AND (%s IS NULL OR p.submitter_id = %s)
                ORDER BY c.id
                """,
                (user_id, user_id),
            )
            return [int(row[0]) for row in cursor.fetchall()]

    def pending_papers(
        self,
        connection: DatabaseConnection,
        conference_id: int,
    ) -> list[tuple[int, int]]:
        """查询会议内尚未判定送审资格的论文及提交人。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。

        Returns:
            待判定的论文列表，每项依次包含论文编号和提交人账号编号。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, submitter_id
                FROM papers
                WHERE conference_id = %s
                  AND eligibility = 'pending'
                  AND deleted_at IS NULL
                ORDER BY id
                FOR UPDATE
                """,
                (conference_id,),
            )
            return [(int(row[0]), int(row[1])) for row in cursor.fetchall()]

    def save_eligibility(
        self,
        connection: DatabaseConnection,
        paper_id: int,
        eligible: bool,
    ) -> None:
        """记录一次截止判定；更新版本使旧页面重新加载状态。

        Args:
            connection: 调用方当前的数据库连接。
            paper_id: 目标论文的编号。
            eligible: 论文当前是否具备送审资格。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE papers
                SET eligibility = %s,
                    eligibility_checked_at = clock_timestamp(),
                    updated_at = clock_timestamp()
                WHERE id = %s
                """,
                ('eligible' if eligible else 'ineligible', paper_id),
            )

    def list_owned(
        self,
        connection: DatabaseConnection,
        user_id: int,
        limit: int,
        offset: int,
    ) -> list[PaperListItem]:
        """分页查询本人提交且未删除的论文，会议下架不影响本人查询。

        Args:
            connection: 调用方当前的数据库连接。
            user_id: 目标用户账号的编号。
            limit: 最多返回或处理的记录数。
            offset: 分页查询时跳过的记录数。

        Returns:
            符合业务查询条件的记录列表，无匹配时返回空列表。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """
                SELECT p.id,
                       p.paper_number,
                       p.conference_id,
                       c.name AS conference_name,
                       p.title_zh,
                       p.title_en,
                       p.paper_type,
                       p.abstract_zh,
                       p.created_at,
                       p.eligibility,
                       p.eligibility_checked_at,
                       p.withdrawn_at,
                       p.exited_at,
                       COALESCE(
                           (
                               SELECT string_agg(a.name, ', ' ORDER BY a.author_order)
                               FROM paper_authors a
                               WHERE a.paper_id = p.id
                           ),
                           ''
                       ) AS author_names
                FROM papers p
                JOIN conferences c ON c.id = p.conference_id
                WHERE p.submitter_id = %s
                  AND p.deleted_at IS NULL
                ORDER BY p.id DESC
                LIMIT %s OFFSET %s
                """,
                (user_id, limit, offset),
            )
            return [
                PaperListItem.model_validate(
                    {
                        **row,
                        'id': str(row['id']),
                        'conference_id': str(row['conference_id']),
                    }
                )
                for row in cursor.fetchall()
            ]

    def count_owned(self, connection: DatabaseConnection, user_id: int) -> int:
        """统计本人未删除的投稿，不按会议是否公开过滤。

        Args:
            connection: 调用方当前的数据库连接。
            user_id: 目标用户账号的编号。

        Returns:
            本次操作统计或处理的记录数量。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM papers
                WHERE submitter_id = %s
                  AND deleted_at IS NULL
                """,
                (user_id,),
            )
            row = cursor.fetchone()
            assert row is not None
            return int(row[0])

    def find_owned(
        self,
        connection: DatabaseConnection,
        paper_id: int,
        user_id: int,
    ) -> PaperDetail | None:
        """查询提交人自己的原稿、作者、署名单位和附件。

        Args:
            connection: 调用方当前的数据库连接。
            paper_id: 目标论文的编号。
            user_id: 目标用户账号的编号。

        Returns:
            作者自己提交的有效原稿详情，包含署名、单位及文件。找不到可访问的原稿时返回 None。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            # 读取论文主表与所属会议名称，校验提交人归属
            cursor.execute(
                """
                SELECT p.id,
                       p.paper_number,
                       p.conference_id,
                       c.name AS conference_name,
                       p.title_zh,
                       p.title_en,
                       p.paper_type,
                       p.abstract_zh,
                       p.abstract_en,
                       p.created_at,
                       p.updated_at,
                       p.body_file_id,
                       p.withdrawn_at,
                       p.exited_at,
                       p.eligibility,
                       p.eligibility_checked_at,
                       p.withdrawal_reason
                FROM papers p
                JOIN conferences c ON c.id = p.conference_id
                WHERE p.id = %s
                  AND p.submitter_id = %s
                  AND p.deleted_at IS NULL
                """,
                (paper_id, user_id),
            )
            row = cursor.fetchone()
            if row is None:
                return None

            detail = PaperDetail.model_validate(
                {
                    **row,
                    'id': str(row['id']),
                    'conference_id': str(row['conference_id']),
                    'body_file_id': (
                        str(row['body_file_id'])
                        if row['body_file_id'] is not None
                        else None
                    ),
                    'author_names': '',
                }
            )

            # 加载署名单位与作者-单位多对多关联
            cursor.execute(
                """
                SELECT id, institution, department, postal_code
                FROM paper_affiliations
                WHERE paper_id = %s
                ORDER BY id
                """,
                (paper_id,),
            )
            detail.affiliations = [
                PaperAffiliation.model_validate({**unit, 'id': str(unit['id'])})
                for unit in cursor.fetchall()
            ]

            cursor.execute(
                """
                SELECT author_id, affiliation_id
                FROM paper_author_affiliations
                WHERE paper_id = %s
                ORDER BY affiliation_id
                """,
                (paper_id,),
            )
            links: dict[int, list[str]] = {}
            for link in cursor.fetchall():
                links.setdefault(int(link['author_id']), []).append(
                    str(link['affiliation_id'])
                )

            # 按署名次序加载作者并拼接展示用作者名串
            cursor.execute(
                """
                SELECT id,
                       name,
                       pinyin,
                       email,
                       author_order,
                       is_co_first,
                       corresponding_order
                FROM paper_authors
                WHERE paper_id = %s
                ORDER BY author_order
                """,
                (paper_id,),
            )
            detail.authors = [
                PaperAuthor.model_validate(
                    {
                        **author,
                        'id': str(author['id']),
                        'affiliation_ids': links.get(int(author['id']), []),
                    }
                )
                for author in cursor.fetchall()
            ]
            detail.author_names = ', '.join(author.name for author in detail.authors)

            # 加载双语关键词与原稿附件编号列表
            cursor.execute(
                """
                SELECT keyword_zh, keyword_en
                FROM paper_keywords
                WHERE paper_id = %s
                ORDER BY normalized_en
                """,
                (paper_id,),
            )
            detail.keywords = [
                PaperKeywordInput.model_validate(keyword)
                for keyword in cursor.fetchall()
            ]

            cursor.execute(
                """
                SELECT file_id
                FROM paper_attachments
                WHERE paper_id = %s
                ORDER BY file_id
                """,
                (paper_id,),
            )
            detail.attachment_file_ids = [
                str(item['file_id']) for item in cursor.fetchall()
            ]

            # 时间线只读取作者已经可见的事件，重复退回按检查版本区分
            cursor.execute(
                """
                WITH paper AS (
                    SELECT p.*, c.review_starts_at
                    FROM papers p
                    JOIN conferences c ON c.id = p.conference_id
                    WHERE p.id = %s
                ),
                events AS (
                    SELECT '登记投稿' AS label, created_at AS occurred_at
                    FROM paper
                    UNION ALL
                    SELECT '未取得送审资格', eligibility_checked_at
                    FROM paper
                    WHERE eligibility = 'ineligible'
                    UNION ALL
                    SELECT '开始评审', greatest(min(t.published_at), p.review_starts_at)
                    FROM paper p
                    JOIN review_tasks t ON t.paper_id = p.id
                    WHERE t.published_at IS NOT NULL
                    GROUP BY p.review_starts_at
                    UNION ALL
                    SELECT '首次发布评审意见', min(r.published_at)
                    FROM paper p
                    JOIN review_tasks t ON t.paper_id = p.id
                    JOIN initial_reviews r ON r.task_id = t.id
                    UNION ALL
                    SELECT CASE WHEN d.decision = 'accept' THEN '已录用' ELSE '未录用' END,
                           d.published_at
                    FROM paper p
                    JOIN paper_decisions d ON d.paper_id = p.id
                    UNION ALL
                    SELECT '首次提交定稿', f.submitted_at
                    FROM paper p
                    JOIN final_submissions f ON f.paper_id = p.id
                    UNION ALL
                    SELECT '重新提交 V' || f.content_version::text, f.updated_at
                    FROM paper p
                    JOIN final_submissions f ON f.paper_id = p.id
                    WHERE f.content_version > 1
                    UNION ALL
                    SELECT CASE WHEN k.result = 'pass'
                                THEN '定稿检查通过 V'
                                ELSE '定稿退回修改 V'
                           END || k.checked_version::text,
                           k.checked_at
                    FROM paper p
                    JOIN final_checks k ON k.paper_id = p.id
                    UNION ALL
                    SELECT '已撤稿', withdrawn_at
                    FROM paper
                    UNION ALL
                    SELECT '录用后退出', exited_at
                    FROM paper
                )
                SELECT label, occurred_at
                FROM events
                WHERE occurred_at <= clock_timestamp()
                ORDER BY occurred_at, label
                """,
                (paper_id,),
            )
            detail.timeline = [
                PaperMilestone.model_validate(event) for event in cursor.fetchall()
            ]
            return detail

    def lock_owned(
        self,
        connection: DatabaseConnection,
        paper_id: int,
        user_id: int,
    ) -> bool:
        """锁定提交人自己的未删除论文以供编辑或撤稿。

        Args:
            connection: 调用方当前的数据库连接。
            paper_id: 目标论文的编号。
            user_id: 目标用户账号的编号。

        Returns:
            满足上述条件时返回 True，否则返回 False。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id
                FROM papers
                WHERE id = %s
                  AND submitter_id = %s
                  AND deleted_at IS NULL
                FOR UPDATE
                """,
                (paper_id, user_id),
            )
            return cursor.fetchone() is not None

    def update_content(
        self,
        connection: DatabaseConnection,
        current: PaperDetail,
        data: PaperUpdate,
        user_ids: dict[str, int],
    ) -> None:
        """保存原稿及其署名、单位、关键词和文件关联。

        继续使用已有项目的编号，新项目取得独立编号。

        Args:
            connection: 调用方当前的数据库连接。
            current: 调用方读取的当前业务记录或修改前的状态。
            data: 此次请求中待校验并处理的业务表单。
            user_ids: 本次操作涉及的用户账号编号列表。
        """
        paper_id = int(current.id)
        author_ids = {int(author.id) for author in data.authors if author.id is not None}
        unit_ids = {int(unit.id) for unit in data.affiliations if unit.id is not None}

        with connection.cursor() as cursor:
            # 清空旧的作者-单位关联，并删除本次已移除的作者和单位
            cursor.execute(
                """
                DELETE FROM paper_author_affiliations
                WHERE paper_id = %s
                """,
                (paper_id,),
            )
            for author in current.authors:
                if int(author.id) not in author_ids:
                    cursor.execute(
                        """
                        DELETE FROM paper_authors
                        WHERE paper_id = %s
                          AND id = %s
                        """,
                        (paper_id, author.id),
                    )
            for unit in current.affiliations:
                if int(unit.id) not in unit_ids:
                    cursor.execute(
                        """
                        DELETE FROM paper_affiliations
                        WHERE paper_id = %s
                          AND id = %s
                        """,
                        (paper_id, unit.id),
                    )

            # 避开旧值和新值，逐行暂存，避免交换1、2次序或邮箱时触发唯一约束
            used_orders = (
                {author.author_order for author in current.authors}
                | {author.author_order for author in data.authors}
            )
            used_emails = (
                {author.email for author in current.authors}
                | {author.email for author in data.authors}
            )
            temporary_order = 1
            for author in current.authors:
                if int(author.id) not in author_ids:
                    continue
                while temporary_order in used_orders:
                    temporary_order += 1
                used_orders.add(temporary_order)

                temporary_email = f'temporary-{author.id}@invalid.local'
                while temporary_email in used_emails:
                    temporary_email = 'x' + temporary_email
                used_emails.add(temporary_email)

                cursor.execute(
                    """
                    UPDATE paper_authors
                    SET author_order = %s,
                        corresponding_order = NULL,
                        email = %s,
                        user_id = NULL
                    WHERE paper_id = %s
                      AND id = %s
                    """,
                    (temporary_order, temporary_email, paper_id, author.id),
                )

            # 更新已有单位或插入新单位，记录表单 client_key 到数据库主键的映射
            units: dict[str, int] = {}
            for new_unit in data.affiliations:
                if new_unit.id is None:
                    units.update(
                        self.create_affiliations(connection, paper_id, [new_unit])
                    )
                else:
                    cursor.execute(
                        """
                        UPDATE paper_affiliations
                        SET institution = %s,
                            department = %s,
                            postal_code = %s
                        WHERE paper_id = %s
                          AND id = %s
                        """,
                        (
                            new_unit.institution,
                            new_unit.department,
                            new_unit.postal_code,
                            paper_id,
                            new_unit.id,
                        ),
                    )
                    units[new_unit.client_key] = int(new_unit.id)

            # 写入最终作者信息并重建作者-单位关联
            for new_author in data.authors:
                if new_author.id is None:
                    self.create_authors(
                        connection,
                        paper_id,
                        [new_author],
                        units,
                        user_ids,
                    )
                else:
                    cursor.execute(
                        """
                        UPDATE paper_authors
                        SET name = %s,
                            pinyin = %s,
                            email = %s,
                            user_id = %s,
                            author_order = %s,
                            is_co_first = %s,
                            corresponding_order = %s
                        WHERE paper_id = %s
                          AND id = %s
                        """,
                        (
                            new_author.name,
                            new_author.pinyin,
                            new_author.email,
                            user_ids.get(new_author.email),
                            new_author.author_order,
                            new_author.is_co_first,
                            new_author.corresponding_order,
                            paper_id,
                            new_author.id,
                        ),
                    )
                    for key in new_author.affiliation_keys:
                        cursor.execute(
                            """
                            INSERT INTO paper_author_affiliations (
                                paper_id,
                                author_id,
                                affiliation_id
                            )
                            VALUES (%s, %s, %s)
                            """,
                            (paper_id, new_author.id, units[key]),
                        )

            # 全量重建关键词与附件关联，并更新论文主表及更新时间
            cursor.execute(
                """
                DELETE FROM paper_keywords
                WHERE paper_id = %s
                """,
                (paper_id,),
            )
            self.create_keywords(connection, paper_id, data.keywords)

            cursor.execute(
                """
                DELETE FROM paper_attachments
                WHERE paper_id = %s
                """,
                (paper_id,),
            )
            self.create_attachments(connection, paper_id, data.attachment_file_ids)

            cursor.execute(
                """
                UPDATE papers
                SET title_zh = %s,
                    title_en = %s,
                    abstract_zh = %s,
                    abstract_en = %s,
                    paper_type = %s,
                    body_file_id = %s,
                    updated_at = clock_timestamp()
                WHERE id = %s
                """,
                (
                    data.title_zh,
                    data.title_en,
                    data.abstract_zh,
                    data.abstract_en,
                    data.paper_type,
                    data.body_file_id,
                    paper_id,
                ),
            )

    def number_exists(self, connection: DatabaseConnection, paper_number: str) -> bool:
        """插入发生唯一冲突后确认正式编号是否已被使用。

        Args:
            connection: 调用方当前的数据库连接。
            paper_number: 分配给论文并对用户展示的编号。

        Returns:
            满足上述条件时返回 True，否则返回 False。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT 1
                FROM papers
                WHERE paper_number = %s
                """,
                (paper_number,),
            )
            return cursor.fetchone() is not None

    def create(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        submitter_id: int,
        paper_number: str,
        data: PaperCreate,
    ) -> int:
        """保存新登记的论文基本资料并返回其内部编号。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            submitter_id: 登记提交该论文的作者账号编号。
            paper_number: 分配给论文并对用户展示的编号。
            data: 此次请求中待校验并处理的业务表单。

        Returns:
            所创建记录的内部编号。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO papers (
                    conference_id,
                    submitter_id,
                    paper_number,
                    paper_type,
                    title_zh,
                    title_en,
                    abstract_zh,
                    abstract_en,
                    body_file_id
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    conference_id,
                    submitter_id,
                    paper_number,
                    data.paper_type,
                    data.title_zh,
                    data.title_en,
                    data.abstract_zh,
                    data.abstract_en,
                    data.body_file_id,
                ),
            )
            row = cursor.fetchone()
            assert row is not None
            return int(row[0])

    def create_affiliations(
        self,
        connection: DatabaseConnection,
        paper_id: int,
        affiliations: list[PaperAffiliationInput],
    ) -> dict[str, int]:
        """保存论文署名单位并返回表单标识与单位编号的映射。

        Args:
            connection: 调用方当前的数据库连接。
            paper_id: 目标论文的编号。
            affiliations: 论文可供作者选择的署名单位。

        Returns:
            字典，键为表单中的临时单位标识，值为保存后的署名单位编号。
        """
        unit_ids: dict[str, int] = {}
        with connection.cursor() as cursor:
            for unit in affiliations:
                cursor.execute(
                    """
                    INSERT INTO paper_affiliations (
                        paper_id,
                        institution,
                        department,
                        postal_code
                    )
                    VALUES (%s, %s, %s, %s)
                    RETURNING id
                    """,
                    (paper_id, unit.institution, unit.department, unit.postal_code),
                )
                row = cursor.fetchone()
                assert row is not None
                unit_ids[unit.client_key] = int(row[0])
        return unit_ids

    def create_authors(
        self,
        connection: DatabaseConnection,
        paper_id: int,
        authors: list[PaperAuthorInput],
        unit_ids: dict[str, int],
        user_ids: dict[str, int],
    ) -> None:
        """保存论文署名作者及每位作者对应的单位关联。

        Args:
            connection: 调用方当前的数据库连接。
            paper_id: 目标论文的编号。
            authors: 论文按署名顺序记录的作者。
            unit_ids: 将本次表单的署名单位标识映射到已保存的单位编号。
            user_ids: 本次操作涉及的用户账号编号列表。
        """
        with connection.cursor() as cursor:
            for author in authors:
                cursor.execute(
                    """
                    INSERT INTO paper_authors (
                        paper_id,
                        user_id,
                        name,
                        pinyin,
                        email,
                        author_order,
                        is_co_first,
                        corresponding_order
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    (
                        paper_id,
                        user_ids.get(author.email),
                        author.name,
                        author.pinyin,
                        author.email,
                        author.author_order,
                        author.is_co_first,
                        author.corresponding_order,
                    ),
                )
                row = cursor.fetchone()
                assert row is not None
                author_id = int(row[0])

                # 按表单中的单位临时标识写入作者-单位关联
                for key in author.affiliation_keys:
                    cursor.execute(
                        """
                        INSERT INTO paper_author_affiliations (
                            paper_id,
                            author_id,
                            affiliation_id
                        )
                        VALUES (%s, %s, %s)
                        """,
                        (paper_id, author_id, unit_ids[key]),
                    )

    def create_keywords(
        self,
        connection: DatabaseConnection,
        paper_id: int,
        keywords: list[PaperKeywordInput],
    ) -> None:
        """保存双语关键词，英文规范化值用于同论文查重和后续评审匹配。

        Args:
            connection: 调用方当前的数据库连接。
            paper_id: 目标论文的编号。
            keywords: 用于展示或匹配的领域关键词。
        """
        with connection.cursor() as cursor:
            for keyword in keywords:
                cursor.execute(
                    """
                    INSERT INTO paper_keywords (
                        paper_id,
                        keyword_zh,
                        keyword_en,
                        normalized_en
                    )
                    VALUES (%s, %s, %s, %s)
                    """,
                    (
                        paper_id,
                        keyword.keyword_zh,
                        keyword.keyword_en,
                        keyword.keyword_en.lower(),
                    ),
                )

    def create_attachments(
        self,
        connection: DatabaseConnection,
        paper_id: int,
        file_ids: list[str],
    ) -> None:
        """保存已选补充材料与本篇论文之间的关联。

        Args:
            connection: 调用方当前的数据库连接。
            paper_id: 目标论文的编号。
            file_ids: 待关联的补充材料文件编号列表。
        """
        with connection.cursor() as cursor:
            for file_id in file_ids:
                cursor.execute(
                    """
                    INSERT INTO paper_attachments (paper_id, file_id)
                    VALUES (%s, %s)
                    """,
                    (paper_id, file_id),
                )
