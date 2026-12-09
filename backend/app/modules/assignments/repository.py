"""提供论文与审稿人分配的数据库查询及写入。"""

from collections import defaultdict

from psycopg2.extensions import connection as DatabaseConnection

from app.modules.assignments.types import (
    Assignment,
    AssignmentSnapshot,
    MatchingPaper,
    MatchingReviewer,
    PlanPaper,
    StoredAssignment,
)


class AssignmentRepository:
    """访问论文与审稿人分配所需的数据库记录。"""
    def add_manual(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        snapshot: AssignmentSnapshot,
        paper_id: int,
        reviewer_id: int,
        note: str,
    ) -> None:
        """为指定论文保存一条待发布的人工审稿任务。

        Args:
            connection: 外层事务连接。
            conference_id: 目标会议编号。
            snapshot: 当前锁内分配快照，用于判断方案是否存在及分配匿名代号。
            paper_id: 被分配的论文编号。
            reviewer_id: 被指派的审稿人用户编号。
            note: 已校验的人工选择原因。
        """
        # 匿名代号按 R1、R2... 递增，避开该论文全部已有（含历史）任务代号
        codes = {
            task.anonymous_code
            for task in snapshot.tasks
            if task.paper_id == paper_id
        }
        number = 1
        while f'R{number}' in codes:
            number += 1

        # 如尚未建立方案主记录则先创建，再插入人工任务
        with connection.cursor() as cursor:
            if not snapshot.plan_exists:
                cursor.execute(
                    """
                    INSERT INTO review_assignment_plans (conference_id)
                    VALUES (%s)
                    """,
                    (conference_id,),
                )

            cursor.execute(
                """
                INSERT INTO review_tasks (
                    conference_id,
                    paper_id,
                    reviewer_id,
                    anonymous_code,
                    assignment_source,
                    assignment_note
                )
                VALUES (%s, %s, %s, %s, 'manual', %s)
                """,
                (conference_id, paper_id, reviewer_id, f'R{number}', note),
            )

    def remove_pending(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        task_id: int,
    ) -> None:
        """移除当前会议分配中尚未发布的指定审稿任务。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            task_id: 目标审稿任务的编号。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                DELETE FROM review_tasks
                WHERE conference_id = %s
                  AND id = %s
                  AND published_at IS NULL
                """,
                (conference_id, task_id),
            )

    def publish_pending(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        operator_id: int,
    ) -> None:
        """发布有效论文中待确认的任务并记录首次发布信息。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            operator_id: 执行本次操作的登录用户编号。
        """
        with connection.cursor() as cursor:
            # 仅在首次发布时写入 first_published_at 与 published_by，后续补发不覆盖
            cursor.execute(
                """
                UPDATE review_assignment_plans
                SET first_published_at = clock_timestamp(),
                    published_by = %s
                WHERE conference_id = %s
                  AND first_published_at IS NULL
                """,
                (operator_id, conference_id),
            )

            # 仅发布当前仍有效且具备送审资格论文的未发布草案
            cursor.execute(
                """
                UPDATE review_tasks
                SET published_at = clock_timestamp()
                WHERE conference_id = %s
                  AND published_at IS NULL
                  AND paper_id IN (
                      SELECT id
                      FROM papers
                      WHERE conference_id = %s
                        AND eligibility = 'eligible'
                        AND deleted_at IS NULL
                        AND withdrawn_at IS NULL
                        AND exited_at IS NULL
                  )
                """,
                (conference_id, conference_id),
            )

    def snapshot(
        self,
        connection: DatabaseConnection,
        conference_id: int,
    ) -> AssignmentSnapshot:
        """查询会议论文、审稿人、回避关系和已有分配任务。

        调用方须持有会议锁。历史任务用于展示，仍有效的任务用于计算容量。

        Args:
            connection: 外层已持有会议行锁的事务连接。
            conference_id: 目标会议编号。

        Returns:
            包含论文、审稿人、已有任务（含历史任务）、目标人数与展示标签的 AssignmentSnapshot。
        """
        with connection.cursor() as cursor:
            # 读取会议的目标审稿人数与是否已过投稿截止时间
            cursor.execute(
                """
                SELECT target_review_count,
                       paper_due_at IS NOT NULL AND paper_due_at <= clock_timestamp()
                FROM conferences
                WHERE id = %s
                """,
                (conference_id,),
            )
            row = cursor.fetchone()
            assert row is not None
            target = int(row[0])
            can_generate = bool(row[1])  # 仅投稿截止后允许自动生成方案

            # 统一按主键升序加行锁（先论文再审稿人），防止并发修改引起死锁
            cursor.execute(
                """
                SELECT id,
                       submitter_id,
                       eligibility = 'eligible'
                           AND deleted_at IS NULL
                           AND withdrawn_at IS NULL
                           AND exited_at IS NULL
                FROM papers
                WHERE conference_id = %s
                ORDER BY id
                FOR UPDATE
                """,
                (conference_id,),
            )
            paper_rows = cursor.fetchall()

            cursor.execute(
                """
                SELECT user_id, review_capacity
                FROM conference_reviewers
                WHERE conference_id = %s
                ORDER BY user_id
                FOR UPDATE
                """,
                (conference_id,),
            )
            reviewer_rows = cursor.fetchall()

            # 批量加载论文关键词、署名作者（账号+邮箱）及人工回避关系
            paper_words: dict[int, list[str]] = defaultdict(list)
            cursor.execute(
                """
                SELECT k.paper_id, k.keyword_en
                FROM paper_keywords k
                JOIN papers p ON p.id = k.paper_id
                WHERE p.conference_id = %s
                ORDER BY k.paper_id, k.normalized_en
                """,
                (conference_id,),
            )
            for pid, word in cursor.fetchall():
                paper_words[pid].append(word)

            emails: dict[int, list[str]] = defaultdict(list)
            authors: dict[int, set[int]] = defaultdict(set)
            cursor.execute(
                """
                SELECT a.paper_id, a.email, a.user_id
                FROM paper_authors a
                JOIN papers p ON p.id = a.paper_id
                WHERE p.conference_id = %s
                ORDER BY a.paper_id, a.id
                """,
                (conference_id,),
            )
            for pid, email, uid in cursor.fetchall():
                emails[pid].append(email)
                if uid is not None:
                    authors[pid].add(uid)

            conflicts: dict[int, set[int]] = defaultdict(set)
            cursor.execute(
                """
                SELECT paper_id, reviewer_id
                FROM paper_reviewer_conflicts
                WHERE conference_id = %s
                ORDER BY paper_id, reviewer_id
                """,
                (conference_id,),
            )
            for pid, uid in cursor.fetchall():
                conflicts[pid].add(uid)

            # 提交人账号强制并入回避集合，确保作者与提交人均参与回避
            papers = [
                MatchingPaper(
                    pid,
                    conference_id,
                    tuple(paper_words[pid]),
                    tuple(emails[pid]),
                    frozenset(authors[pid] | {submitter}),
                    frozenset(conflicts[pid]),
                    eligible,
                )
                for pid, submitter, eligible in paper_rows
            ]

            # 组装管理端展示用的论文编号与中文标题标签
            cursor.execute(
                """
                SELECT id, paper_number, title_zh
                FROM papers
                WHERE conference_id = %s
                ORDER BY id
                """,
                (conference_id,),
            )
            eligible_ids = {paper.id for paper in papers if paper.eligible}
            labels = tuple(
                PlanPaper(pid, number, title, pid in eligible_ids)
                for pid, number, title in cursor.fetchall()
            )

            # 批量加载审稿人邮箱与领域关键词
            cursor.execute(
                """
                SELECT u.id, u.email
                FROM users u
                JOIN conference_reviewers r ON r.user_id = u.id
                WHERE r.conference_id = %s
                ORDER BY u.id
                """,
                (conference_id,),
            )
            reviewer_emails = dict(cursor.fetchall())

            reviewer_words: dict[int, list[str]] = defaultdict(list)
            cursor.execute(
                """
                SELECT reviewer_id, keyword_en
                FROM reviewer_keywords
                WHERE conference_id = %s
                ORDER BY reviewer_id, normalized_en
                """,
                (conference_id,),
            )
            for uid, word in cursor.fetchall():
                reviewer_words[uid].append(word)

            reviewers = [
                MatchingReviewer(
                    uid,
                    conference_id,
                    reviewer_emails[uid],
                    tuple(reviewer_words[uid]),
                    capacity,
                )
                for uid, capacity in reviewer_rows
            ]

            # 查询全部已有任务；已删除/撤稿/退出论文的任务标记为 historical
            cursor.execute(
                """
                SELECT t.id,
                       t.paper_id,
                       t.reviewer_id,
                       t.anonymous_code,
                       t.assignment_source,
                       t.assignment_note,
                       t.published_at,
                       p.deleted_at IS NOT NULL
                           OR p.withdrawn_at IS NOT NULL
                           OR p.exited_at IS NOT NULL,
                       p.paper_number,
                       p.title_zh,
                       u.name,
                       u.email
                FROM review_tasks t
                JOIN papers p ON p.id = t.paper_id
                JOIN users u ON u.id = t.reviewer_id
                WHERE t.conference_id = %s
                ORDER BY t.id
                """,
                (conference_id,),
            )
            tasks = tuple(StoredAssignment(*task) for task in cursor.fetchall())

            # 检查该会议是否已初始化分配方案主记录
            cursor.execute(
                """
                SELECT 1
                FROM review_assignment_plans
                WHERE conference_id = %s
                """,
                (conference_id,),
            )
            return AssignmentSnapshot(
                papers,
                reviewers,
                tasks,
                target,
                cursor.fetchone() is not None,
                labels,
                can_generate,
            )

    def replace_pending(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        snapshot: AssignmentSnapshot,
        assignments: tuple[Assignment, ...],
    ) -> None:
        """重建有效论文的未发布任务，已发布任务与历史任务原样保留。

        Args:
            connection: 外层事务连接。
            conference_id: 目标会议编号。
            snapshot: 当前锁内分配快照。
            assignments: 算法生成的完整分配配对（包含需保留的固定任务）。
        """
        # 收集所有不可变动的任务配对及其已占用匿名代号
        retained = [
            task
            for task in snapshot.tasks
            if task.published_at is not None or task.historical
        ]
        pairs = {(task.paper_id, task.reviewer_id) for task in retained}
        codes: dict[int, set[str]] = defaultdict(set)
        for task in retained:
            codes[task.paper_id].add(task.anonymous_code)

        with connection.cursor() as cursor:
            if not snapshot.plan_exists:
                cursor.execute(
                    """
                    INSERT INTO review_assignment_plans (conference_id)
                    VALUES (%s)
                    """,
                    (conference_id,),
                )

            # 仅清除有效论文的未发布草案，历史与已发布任务不受影响
            cursor.execute(
                """
                DELETE FROM review_tasks
                WHERE conference_id = %s
                  AND published_at IS NULL
                  AND paper_id IN (
                      SELECT id
                      FROM papers
                      WHERE conference_id = %s
                        AND deleted_at IS NULL
                        AND withdrawn_at IS NULL
                        AND exited_at IS NULL
                  )
                """,
                (conference_id, conference_id),
            )

            # 逐条写入新增的自动分配任务，已保留配对直接跳过
            for pair in assignments:
                if (pair.paper_id, pair.reviewer_id) in pairs:
                    continue

                # 为新增自动任务顺延分配未占用的匿名代号
                number = 1
                while f'R{number}' in codes[pair.paper_id]:
                    number += 1
                code = f'R{number}'
                codes[pair.paper_id].add(code)

                cursor.execute(
                    """
                    INSERT INTO review_tasks (
                        conference_id,
                        paper_id,
                        reviewer_id,
                        anonymous_code,
                        assignment_source
                    )
                    VALUES (%s, %s, %s, %s, 'auto')
                    """,
                    (conference_id, pair.paper_id, pair.reviewer_id, code),
                )
