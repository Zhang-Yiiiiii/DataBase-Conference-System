from datetime import datetime
from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor
from app.modules.reviews.discussion_schemas import DiscussionPaper
from app.modules.reviews.reassessment import ReassessmentForm
from app.modules.decisions.schemas import DecisionContext,DecisionRecord,ReviewSummary,DecisionForm


class DecisionRepository:
    def load(self, connection: DatabaseConnection, paper: DiscussionPaper) -> DecisionContext:
        """调用前已锁会议和论文，读取有效期限及各任务复评进度。"""
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute('''SELECT p.eligibility,COALESCE(p.special_reassessment_due_at,c.reassessment_due_at) AS reassessment_due_at,
                COALESCE(p.special_decision_publish_at,c.decision_publish_at) AS decision_publish_at,
                COALESCE(p.special_final_due_at,c.final_due_at) AS final_due_at,p.exited_at,p.exit_reason
                FROM papers p JOIN conferences c ON c.id=p.conference_id WHERE p.id=%s''',(paper.id,))
            row=cursor.fetchone()
            assert row is not None
            cursor.execute('SELECT decision,reason,confirmed_at,published_at,updated_at FROM paper_decisions WHERE paper_id=%s',(paper.id,))
            record=cursor.fetchone()
            cursor.execute('''SELECT t.id::text AS task_id,t.anonymous_code,(i.submitted_at IS NOT NULL) AS initial_submitted,
                r.recommendation,r.reason,r.updated_at FROM review_tasks t LEFT JOIN initial_reviews i ON i.task_id=t.id
                LEFT JOIN review_reassessments r ON r.task_id=t.id WHERE t.paper_id=%s AND t.published_at IS NOT NULL ORDER BY t.id''',(paper.id,))
            reviews=[ReviewSummary(task_id=item['task_id'],anonymous_code=item['anonymous_code'],initial_submitted=item['initial_submitted'],
                reassessment=ReassessmentForm(recommendation=item['recommendation'],reason=item['reason']) if item['recommendation'] else None,
                updated_at=item['updated_at']) for item in cursor.fetchall()]
            return DecisionContext(paper=paper,**row,record=DecisionRecord.model_validate(record) if record else None,reviews=reviews)

    def confirm(self, connection: DatabaseConnection, paper_id: int, user_id: int, form: DecisionForm, now: datetime, exists: bool) -> None:
        """保存人工决定及确认人，修改只作用于未发布决定。"""
        with connection.cursor() as cursor:
            if exists:
                cursor.execute("UPDATE paper_decisions SET decision=%s,reason=%s,confirmed_by=%s,confirmed_at=%s,updated_at=GREATEST(%s,updated_at+INTERVAL '1 microsecond') WHERE paper_id=%s",
                    (form.decision,form.reason,user_id,now,now,paper_id))
            else:
                cursor.execute('INSERT INTO paper_decisions(paper_id,decision,reason,confirmed_by,confirmed_at,updated_at) VALUES (%s,%s,%s,%s,%s,%s)',(paper_id,form.decision,form.reason,user_id,now,now))

    def due_papers(self, connection: DatabaseConnection) -> list[int]:
        """到时的有效论文都要检查，未确认决定也要提醒管理员。"""
        with connection.cursor() as cursor:
            cursor.execute('''SELECT p.id FROM papers p JOIN conferences c ON c.id=p.conference_id LEFT JOIN paper_decisions d ON d.paper_id=p.id
                WHERE p.eligibility='eligible' AND p.deleted_at IS NULL AND p.withdrawn_at IS NULL AND p.exited_at IS NULL
                AND COALESCE(p.special_decision_publish_at,c.decision_publish_at)<=clock_timestamp()
                AND d.published_at IS NULL ORDER BY p.id''')
            return [row[0] for row in cursor.fetchall()]

    def publish(self, connection: DatabaseConnection, paper_id: int, now: datetime) -> None:
        """写入结果发布事实，不覆盖人工决定。"""
        with connection.cursor() as cursor:
            cursor.execute('UPDATE paper_decisions SET published_at=GREATEST(%s,confirmed_at) WHERE paper_id=%s AND published_at IS NULL',(now,paper_id))

    def notify_author(self, connection: DatabaseConnection, state: DecisionContext) -> int:
        """首次发布时创建对应决定的消息，唯一事件键阻止重复事件。"""
        assert state.record is not None
        label='录用' if state.record.decision=='accept' else '未录用'
        with connection.cursor() as cursor:
            cursor.execute("""INSERT INTO notifications(conference_id,recipient_id,event_key,message_type,title,content,decision_paper_id)
                VALUES (%s,%s,%s,'decision_published','论文结果已发布',%s,%s) RETURNING id""",
                (state.paper.conference_id,state.paper.submitter_id,f'decision-published:{state.paper.id}',f'论文 {state.paper.paper_number} 的结果为{label}，请在我的论文中查看决定理由。',state.paper.id))
            row=cursor.fetchone()
            assert row is not None
            return int(row[0])

    def exit(self, connection: DatabaseConnection, paper_id: int, user_id: int, reason: str, now: datetime) -> None:
        """记录录用后退出，保留原决定和评审历史。"""
        with connection.cursor() as cursor:
            cursor.execute("UPDATE papers SET exited_at=%s,exited_by=%s,exit_reason=%s,updated_at=GREATEST(%s,updated_at+INTERVAL '1 microsecond') WHERE id=%s",(now,user_id,reason,now,paper_id))
