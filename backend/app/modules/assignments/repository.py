from collections import defaultdict

from psycopg2.extensions import connection as DatabaseConnection

from app.modules.assignments.types import Assignment, AssignmentSnapshot, MatchingPaper, MatchingReviewer, StoredAssignment, PlanPaper


class AssignmentRepository:
    def add_manual(self, connection: DatabaseConnection, conference_id: int, snapshot: AssignmentSnapshot,
                   paper_id: int, reviewer_id: int, note: str) -> None:
        """在已锁定方案中添加人工任务，匿名代号避开本论文全部已有任务。"""
        codes = {task.anonymous_code for task in snapshot.tasks if task.paper_id == paper_id}
        number = 1
        while f'R{number}' in codes:
            number += 1
        with connection.cursor() as cursor:
            if not snapshot.plan_exists:
                cursor.execute('INSERT INTO review_assignment_plans(conference_id) VALUES (%s)', (conference_id,))
            cursor.execute("INSERT INTO review_tasks(conference_id,paper_id,reviewer_id,anonymous_code,assignment_source,assignment_note) VALUES (%s,%s,%s,%s,'manual',%s)",
                           (conference_id, paper_id, reviewer_id, f'R{number}', note))

    def remove_pending(self, connection: DatabaseConnection, conference_id: int, task_id: int) -> None:
        """调用方检查任务状态后，仅删除本会议未发布任务。"""
        with connection.cursor() as cursor:
            cursor.execute('DELETE FROM review_tasks WHERE conference_id=%s AND id=%s AND published_at IS NULL', (conference_id, task_id))

    def publish_pending(self, connection: DatabaseConnection, conference_id: int, operator_id: int) -> None:
        """首次发布信息及有效任务发布时间在同一事务写入。"""
        with connection.cursor() as cursor:
            cursor.execute('''UPDATE review_assignment_plans SET first_published_at=clock_timestamp(),published_by=%s
                WHERE conference_id=%s AND first_published_at IS NULL''', (operator_id, conference_id))
            cursor.execute("""UPDATE review_tasks SET published_at=clock_timestamp() WHERE conference_id=%s AND published_at IS NULL
                AND paper_id IN (SELECT id FROM papers WHERE conference_id=%s AND eligibility='eligible'
                AND deleted_at IS NULL AND withdrawn_at IS NULL AND exited_at IS NULL)""", (conference_id, conference_id))

    def snapshot(self, connection: DatabaseConnection, conference_id: int) -> AssignmentSnapshot:
        """会议锁内按编号锁论文和审稿身份，再批量组装算法输入。

        作者账号与邮箱均保留；论文状态决定任务是否继续占用容量，历史任务仍返回。
        """
        with connection.cursor() as cursor:
            cursor.execute('SELECT target_review_count, paper_due_at IS NOT NULL AND paper_due_at<=clock_timestamp() FROM conferences WHERE id=%s', (conference_id,))
            row = cursor.fetchone()
            assert row is not None
            target = int(row[0])
            can_generate = bool(row[1])
            cursor.execute("SELECT id,submitter_id,eligibility='eligible' AND deleted_at IS NULL AND withdrawn_at IS NULL AND exited_at IS NULL FROM papers WHERE conference_id=%s ORDER BY id FOR UPDATE", (conference_id,))
            paper_rows = cursor.fetchall()
            cursor.execute('SELECT user_id,review_capacity FROM conference_reviewers WHERE conference_id=%s ORDER BY user_id FOR UPDATE', (conference_id,))
            reviewer_rows = cursor.fetchall()
            paper_words: dict[int, list[str]] = defaultdict(list)
            cursor.execute('SELECT k.paper_id,k.keyword_en FROM paper_keywords k JOIN papers p ON p.id=k.paper_id WHERE p.conference_id=%s ORDER BY k.paper_id,k.normalized_en', (conference_id,))
            for pid, word in cursor.fetchall():
                paper_words[pid].append(word)
            emails: dict[int, list[str]] = defaultdict(list)
            authors: dict[int, set[int]] = defaultdict(set)
            cursor.execute('SELECT a.paper_id,a.email,a.user_id FROM paper_authors a JOIN papers p ON p.id=a.paper_id WHERE p.conference_id=%s ORDER BY a.paper_id,a.id', (conference_id,))
            for pid, email, uid in cursor.fetchall():
                emails[pid].append(email)
                if uid is not None:
                    authors[pid].add(uid)
            conflicts: dict[int, set[int]] = defaultdict(set)
            cursor.execute('SELECT paper_id,reviewer_id FROM paper_reviewer_conflicts WHERE conference_id=%s ORDER BY paper_id,reviewer_id', (conference_id,))
            for pid, uid in cursor.fetchall():
                conflicts[pid].add(uid)
            papers = [MatchingPaper(pid, conference_id, tuple(paper_words[pid]), tuple(emails[pid]),
                                    frozenset(authors[pid] | {submitter}), frozenset(conflicts[pid]), eligible)
                      for pid, submitter, eligible in paper_rows]
            cursor.execute('SELECT id,paper_number,title_zh FROM papers WHERE conference_id=%s ORDER BY id', (conference_id,))
            eligible_ids = {paper.id for paper in papers if paper.eligible}
            labels = tuple(PlanPaper(pid, number, title, pid in eligible_ids) for pid, number, title in cursor.fetchall())
            cursor.execute('SELECT u.id,u.email FROM users u JOIN conference_reviewers r ON r.user_id=u.id WHERE r.conference_id=%s ORDER BY u.id', (conference_id,))
            reviewer_emails = dict(cursor.fetchall())
            reviewer_words: dict[int, list[str]] = defaultdict(list)
            cursor.execute('SELECT reviewer_id,keyword_en FROM reviewer_keywords WHERE conference_id=%s ORDER BY reviewer_id,normalized_en', (conference_id,))
            for uid, word in cursor.fetchall():
                reviewer_words[uid].append(word)
            reviewers = [MatchingReviewer(uid, conference_id, reviewer_emails[uid], tuple(reviewer_words[uid]), capacity)
                         for uid, capacity in reviewer_rows]
            cursor.execute('''SELECT t.id,t.paper_id,t.reviewer_id,t.anonymous_code,t.assignment_source,t.assignment_note,t.published_at,
                p.deleted_at IS NOT NULL OR p.withdrawn_at IS NOT NULL OR p.exited_at IS NOT NULL,
                p.paper_number,p.title_zh,u.name,u.email
                FROM review_tasks t JOIN papers p ON p.id=t.paper_id JOIN users u ON u.id=t.reviewer_id
                WHERE t.conference_id=%s ORDER BY t.id''', (conference_id,))
            tasks = tuple(StoredAssignment(*task) for task in cursor.fetchall())
            cursor.execute('SELECT 1 FROM review_assignment_plans WHERE conference_id=%s', (conference_id,))
            return AssignmentSnapshot(papers, reviewers, tasks, target, cursor.fetchone() is not None, labels, can_generate)

    def replace_pending(self, connection: DatabaseConnection, conference_id: int, snapshot: AssignmentSnapshot,
                        assignments: tuple[Assignment, ...]) -> None:
        """替换有效论文未发布任务；已发布任务和撤稿等历史任务原样保留。

        assignments包含固定任务，已有保留配对不重复插入；新任务published_at为空。
        匿名编号跳过仍保留的编号，避免覆盖历史或固定任务。
        """
        retained = [task for task in snapshot.tasks if task.published_at is not None or task.historical]
        pairs = {(task.paper_id, task.reviewer_id) for task in retained}
        codes: dict[int, set[str]] = defaultdict(set)
        for task in retained:
            codes[task.paper_id].add(task.anonymous_code)
        with connection.cursor() as cursor:
            if not snapshot.plan_exists:
                cursor.execute('INSERT INTO review_assignment_plans(conference_id) VALUES (%s)', (conference_id,))
            cursor.execute("""DELETE FROM review_tasks WHERE conference_id=%s AND published_at IS NULL
                AND paper_id IN (SELECT id FROM papers WHERE conference_id=%s
                AND deleted_at IS NULL AND withdrawn_at IS NULL AND exited_at IS NULL)""", (conference_id, conference_id))
            for pair in assignments:
                if (pair.paper_id, pair.reviewer_id) in pairs:
                    continue
                number = 1
                while f'R{number}' in codes[pair.paper_id]:
                    number += 1
                code = f'R{number}'
                codes[pair.paper_id].add(code)
                cursor.execute("INSERT INTO review_tasks(conference_id,paper_id,reviewer_id,anonymous_code,assignment_source) VALUES (%s,%s,%s,%s,'auto')",
                               (conference_id, pair.paper_id, pair.reviewer_id, code))
