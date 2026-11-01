"""在独立 schema 验证表结构和事务规则。"""
from collections.abc import Callable, Mapping, Sequence
from typing import Any
from psycopg2.extensions import connection as DatabaseConnection

import argparse
import json
import re
import threading
import time
import uuid
from pathlib import Path

import psycopg2
from psycopg2 import sql

ROOT = Path(__file__).resolve().parents[2]


# 通用 SQL 验证器执行不同结构的查询，行内字段类型随 SQL 改变。
SqlParameters = Sequence[object] | Mapping[str, object] | None
SqlRows = list[tuple[Any, ...]]


class SchemaVerifier:
    def __init__(self, settings: dict[str, Any]) -> None:
        self.settings = settings
        self.schema = 'verify_' + uuid.uuid4().hex
        self.results: list[str] = []
        self.created = False
        self.catalog: dict[str, Any] = {}
        self.conn = psycopg2.connect(**settings)

    def connect(self) -> DatabaseConnection:
        conn = psycopg2.connect(**self.settings)
        with conn.cursor() as cur:
            cur.execute(sql.SQL('SET search_path TO {}, pg_catalog').format(sql.Identifier(self.schema)))
            cur.execute("SET TIME ZONE 'UTC'")
            cur.execute("SET statement_timeout = '8000ms'")
        conn.commit()
        return conn

    def run_sql(self, statement: str | sql.Composable, params: SqlParameters = None, conn: DatabaseConnection | None = None) -> SqlRows | None:
        with (conn or self.conn).cursor() as cur:
            cur.execute(statement, params)
            return cur.fetchall() if cur.description else None

    def record(self, name: str) -> None:
        self.results.append(name)
        print('PASS:', name, flush=True)

    def reject(self, name: str, statement: str | sql.Composable, code: str, params: SqlParameters = None) -> None:
        self.run_sql('SAVEPOINT invalid_input')
        try:
            self.run_sql(statement, params)
        except psycopg2.Error as error:
            actual = error.pgcode
            self.run_sql('ROLLBACK TO SAVEPOINT invalid_input')
            assert actual == code, (name, actual, code, error.diag.message_primary)
            self.record(name)
        else:
            self.run_sql('ROLLBACK TO SAVEPOINT invalid_input')
            raise AssertionError('Unexpected acceptance: ' + name)
        finally:
            self.run_sql('RELEASE SAVEPOINT invalid_input')

    def prepare(self) -> None:
        self.run_sql(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(self.schema)))
        self.conn.commit()
        self.created = True
        self.run_sql(sql.SQL('SET search_path TO {}, pg_catalog').format(sql.Identifier(self.schema)))
        for name in ['001_schema.sql', '002_indexes.sql']:
            self.run_sql(ROOT.joinpath('database', name).read_text(encoding='utf-8'))
        self.conn.commit()
        self.record('create all tables and indexes atomically')
        self.catalog['version'] = self.run_sql('SELECT version()')[0][0]
        self.catalog['compatibility'] = self.run_sql('SELECT datcompatibility FROM pg_database WHERE datname=current_database()')[0][0]
        self.catalog['columns'] = self.run_sql('''SELECT table_name, column_name, data_type,
            character_maximum_length, is_nullable, column_default
            FROM information_schema.columns WHERE table_schema=%s ORDER BY table_name, ordinal_position''', (self.schema,))
        self.catalog['constraints'] = self.run_sql('''SELECT c.relname, con.contype, con.conname
            FROM pg_constraint con JOIN pg_class c ON c.oid=con.conrelid
            JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=%s ORDER BY c.relname, con.conname''', (self.schema,))
        self.catalog['indexes'] = self.run_sql('SELECT tablename, indexname, indexdef FROM pg_indexes WHERE schemaname=%s ORDER BY tablename,indexname', (self.schema,))
        assert len({c[0] for c in self.catalog['columns']}) == 36
        assert sum(c[1] == 'p' for c in self.catalog['constraints']) == 36
        self.record('36 tables and 36 primary keys in catalog')
        assert sum(row[1].startswith('idx_') for row in self.catalog['indexes']) == 46
        self.record('46 query indexes exist alongside constraint indexes')

    def fixtures(self) -> None:
        self.run_sql("INSERT INTO users(id,email,password_hash,name) VALUES (1,'author@example.test','test-hash','作者'),(2,'reviewer@example.test','test-hash','专家'),(3,'admin@example.test','test-hash','管理员'),(4,'guest@example.test','test-hash','嘉宾')")
        self.run_sql("INSERT INTO conferences(id,name) VALUES (1,'数据库学术会议'),(2,'另一场会议')")
        for table in ['conference_admins','conference_guests']:
            self.run_sql(f'INSERT INTO {table}(conference_id,user_id) VALUES (1,3),(1,4)')
        self.run_sql('INSERT INTO conference_reviewers(conference_id,user_id,review_capacity) VALUES (1,2,1),(1,3,1),(2,4,1)')
        self.run_sql("INSERT INTO files(id,original_name,storage_key,file_type,size_bytes,uploaded_by) SELECT x,'论文.pdf','paper-'||x,'pdf',100,1 FROM generate_series(1,12) AS x")
        self.run_sql("INSERT INTO papers(id,paper_number,conference_id,submitter_id,title_zh,title_en,abstract_zh,abstract_en,paper_type,body_file_id) SELECT x,'P-'||x,CASE WHEN x=2 THEN 2 ELSE 1 END,1,'论文','Paper','摘要','Abstract','research',x FROM generate_series(1,5) AS x")
        self.run_sql("INSERT INTO paper_authors(id,paper_id,user_id,name,pinyin,email,author_order,corresponding_order) VALUES (1,1,1,'作者','Zuo Zhe','author@example.test',1,1),(2,1,NULL,'共同作者','Gong Tong','co@example.test',2,NULL),(3,1,NULL,'另一作者','Ling Yi','other@example.test',3,NULL),(4,2,NULL,'作者','Zuo Zhe','author@example.test',1,1)")
        self.run_sql("INSERT INTO paper_affiliations(id,paper_id,institution,department,postal_code) VALUES (1,1,'华南理工大学','学院','510000'),(2,2,'大学','学院','510000')")
        self.run_sql('INSERT INTO paper_author_affiliations VALUES (1,1,1),(1,2,1),(1,3,1)')
        self.run_sql("INSERT INTO paper_keywords VALUES (1,'数据库','Database','database'),(1,'系统','Systems','systems'),(1,'事务','Transactions','transactions')")
        self.run_sql("INSERT INTO reviewer_keywords VALUES (1,2,'数据库','Database','database')")
        self.run_sql("INSERT INTO paper_reviewer_conflicts VALUES (1,1,3,'合作关系',3,CURRENT_TIMESTAMP)")
        self.run_sql('INSERT INTO review_assignment_plans(conference_id) VALUES (1),(2)')
        self.run_sql("INSERT INTO review_tasks(id,conference_id,paper_id,reviewer_id,anonymous_code,assignment_source) VALUES (1,1,1,2,'R1','auto')")
        self.run_sql('INSERT INTO initial_reviews(task_id) VALUES (1)')
        self.run_sql("INSERT INTO paper_decisions(paper_id,decision,reason,confirmed_by) VALUES (1,'accept','符合要求',3)")
        self.run_sql("INSERT INTO final_submissions(paper_id,title_zh,title_en,abstract_zh,abstract_en,body_file_id) VALUES (1,'定稿','Final','摘要','Abstract',6)")
        self.run_sql("INSERT INTO final_checks(id,paper_id,checked_version,result,comment,checked_by) VALUES (1,1,1,'return','请调整格式',3)")
        self.run_sql('INSERT INTO paper_attachments VALUES (1,7)')
        self.run_sql('INSERT INTO final_attachments VALUES (1,8)')
        self.run_sql("INSERT INTO conference_topics(id,conference_id,name) VALUES (1,1,'数据库'),(2,2,'其他')")
        self.run_sql("INSERT INTO conference_talks(id,conference_id,topic_id,speaker_id,title) VALUES (1,1,1,4,'主题报告')")
        self.run_sql("INSERT INTO schedule_events(id,conference_id,event_type,talk_id,starts_at,ends_at,location) VALUES (1,1,'talk',1,'2030-06-01 09:00+08','2030-06-01 10:00+08','报告厅')")
        self.run_sql("INSERT INTO schedule_events(id,conference_id,event_type,name,starts_at,ends_at,location) VALUES (2,1,'activity','茶歇','2030-06-01 10:00+08','2030-06-01 10:30+08','大厅'),(3,1,'activity','午餐','2030-06-01 12:00+08','2030-06-01 13:00+08','餐厅')")
        self.run_sql("INSERT INTO conference_announcements(id,conference_id,created_by,title) VALUES (1,1,3,'公告')")
        self.run_sql("INSERT INTO conference_resources(id,conference_id,created_by,title) VALUES (1,1,3,'模板')")
        self.run_sql("INSERT INTO conference_registrations(conference_id,user_id,name,email,phone,institution,department,attendance_start_date,attendance_end_date) VALUES (1,1,'作者','author@example.test','123456','大学','学院','2030-06-01','2030-06-02')")
        self.run_sql("INSERT INTO conference_organizations(id,conference_id,name,organization_type) VALUES (1,1,'大学','host')")
        self.run_sql("INSERT INTO conference_members(id,conference_id,name) VALUES (1,1,'主席'),(2,1,'委员')")
        self.run_sql("INSERT INTO conference_member_positions VALUES (1,'主席'),(1,'委员'),(2,'委员')")
        self.run_sql("INSERT INTO notifications(id,conference_id,recipient_id,event_key,message_type,title,content,task_id) VALUES (1,1,2,'task:1:open','task_open','任务开放','请评审',1)")
        self.run_sql("INSERT INTO email_tasks(id,event_key,notification_id,recipient_email,subject,payload_ciphertext) VALUES (1,'task:1:open:2',1,'reviewer@example.test','评审通知',decode('0102','hex'))")
        for table in ['user_sessions','password_reset_tokens']:
            self.run_sql(f"INSERT INTO {table}(token_hash,user_id,expires_at) VALUES (%s,1,CURRENT_TIMESTAMP+INTERVAL '1 hour')", ('a'*64,))
        # 固定编号测试数据写入后同步序列，后续失败应来自被测约束。
        for table,column,*_ in self.catalog['columns']:
            if column == 'id':
                sequence=self.run_sql('SELECT pg_get_serial_sequence(%s,%s)',(table,column))[0][0]
                if sequence:
                    largest=self.run_sql(sql.SQL('SELECT max(id) FROM {}').format(sql.Identifier(table)))[0][0]
                    if largest:
                        self.run_sql('SELECT setval(%s,%s,true)',(sequence,largest))
        self.conn.commit()
        self.record('fixtures cover every business group and support tables')

    def constraints(self) -> None:
        cases = [
            ('duplicate login email',"INSERT INTO users(email,password_hash) VALUES ('author@example.test','x')",'23505'),
            ('empty login email',"INSERT INTO users(email,password_hash) VALUES ('','x')",'23502'),
            ('blank login email',"INSERT INTO users(email,password_hash) VALUES ('   ','x')",'23514'),
            ('noncanonical login email',"INSERT INTO users(email,password_hash) VALUES ('UPPER@example.test','x')",'23514'),
            ('bounded title length',"UPDATE papers SET title_en=repeat('a',501) WHERE id=1",'22001'),
            ('unknown submitter','UPDATE papers SET submitter_id=999 WHERE id=1','23503'),
            ('duplicate paper number',"UPDATE papers SET paper_number='P-1' WHERE id=3",'23505'),
            ('invalid paper type',"UPDATE papers SET paper_type='unknown' WHERE id=1",'23514'),
            ('author email unique in paper',"UPDATE paper_authors SET email='author@example.test' WHERE id=2",'23505'),
            ('linked author unique in paper','UPDATE paper_authors SET user_id=1 WHERE id=2','23505'),
            ('author order unique','UPDATE paper_authors SET author_order=1 WHERE id=2','23505'),
            ('corresponding order unique','UPDATE paper_authors SET corresponding_order=1 WHERE id=2','23505'),
            ('positive author order','UPDATE paper_authors SET author_order=0 WHERE id=2','23514'),
            ('cross paper affiliation','INSERT INTO paper_author_affiliations VALUES (1,1,2)','23503'),
            ('cross paper author','INSERT INTO paper_author_affiliations VALUES (1,4,1)','23503'),
            ('canonical keyword',"UPDATE paper_keywords SET normalized_en='DATABASE' WHERE normalized_en='database'",'23514'),
            ('duplicate keyword',"INSERT INTO paper_keywords VALUES (1,'数据库','Database','database')",'23505'),
            ('reviewer keywords need conference identity',"INSERT INTO reviewer_keywords VALUES (2,2,'数据库','DB','db')",'23503'),
            ('cross conference conflict',"INSERT INTO paper_reviewer_conflicts VALUES (1,2,4,'原因',3,CURRENT_TIMESTAMP)",'23503'),
            ('negative capacity','UPDATE conference_reviewers SET review_capacity=-1 WHERE conference_id=1 AND user_id=2','23514'),
            ('plan publisher pair','UPDATE review_assignment_plans SET first_published_at=CURRENT_TIMESTAMP WHERE conference_id=1','23514'),
            ('cross conference task paper','UPDATE review_tasks SET paper_id=2 WHERE id=1','23503'),
            ('cross conference task reviewer','UPDATE review_tasks SET reviewer_id=4 WHERE id=1','23503'),
            ('duplicate assignment',"INSERT INTO review_tasks(conference_id,paper_id,reviewer_id,anonymous_code,assignment_source) VALUES (1,1,2,'R2','auto')",'23505'),
            ('duplicate anonymous code',"INSERT INTO review_tasks(conference_id,paper_id,reviewer_id,anonymous_code,assignment_source) VALUES (1,1,3,'R1','auto')",'23505'),
            ('manual reason required',"UPDATE review_tasks SET assignment_source='manual' WHERE id=1",'23514'),
            ('incomplete formal review','UPDATE initial_reviews SET submitted_at=CURRENT_TIMESTAMP WHERE task_id=1','23514'),
            ('review option range','UPDATE initial_reviews SET innovation=5 WHERE task_id=1','23514'),
            ('unsubmitted review publication','UPDATE initial_reviews SET published_at=CURRENT_TIMESTAMP WHERE task_id=1','23514'),
            ('reply requires initial review',"INSERT INTO review_replies(task_id,sender_id,content) VALUES (999,1,'回复')",'23503'),
            ('blank reply',"INSERT INTO review_replies(task_id,sender_id,content) VALUES (1,1,'   ')",'23514'),
            ('empty reassessment reason',"INSERT INTO review_reassessments(task_id,recommendation,reason) VALUES (1,'accept','')",'23502'),
            ('blank decision reason',"UPDATE paper_decisions SET reason='   ' WHERE paper_id=1",'23514'),
            ('final needs body','UPDATE final_submissions SET body_file_id=NULL WHERE paper_id=1','23502'),
            ('positive version','UPDATE final_submissions SET content_version=0 WHERE paper_id=1','23514'),
            ('return requires comment','UPDATE final_checks SET comment=NULL WHERE id=1','23514'),
            ('attachment cannot reuse file','INSERT INTO paper_attachments VALUES (3,7)','23505'),
            ('negative file length','UPDATE files SET size_bytes=-1 WHERE id=1','23514'),
            ('cross conference talk topic','UPDATE conference_talks SET topic_id=2 WHERE id=1','23503'),
            ('speaker requires guest identity','UPDATE conference_talks SET speaker_id=2 WHERE id=1','23503'),
            ('slides publication requires file','UPDATE conference_talks SET slides_public=TRUE WHERE id=1','23514'),
            ('cross conference schedule','UPDATE schedule_events SET conference_id=2 WHERE id=1','23503'),
            ('one schedule per talk',"INSERT INTO schedule_events(conference_id,event_type,talk_id,starts_at,ends_at,location) VALUES (1,'talk',1,'2030-06-01 11:00Z','2030-06-01 12:00Z','报告厅')",'23505'),
            ('schedule ordered time','UPDATE schedule_events SET ends_at=starts_at WHERE id=1','23514'),
            ('activity must have name','UPDATE schedule_events SET name=NULL WHERE id=2','23514'),
            ('published notice needs fields','UPDATE conference_announcements SET is_published=TRUE WHERE id=1','23514'),
            ('published resource needs file','UPDATE conference_resources SET is_published=TRUE WHERE id=1','23514'),
            ('published conference needs dates','UPDATE conferences SET is_published=TRUE WHERE id=1','23514'),
            ('cancel state must have timestamp',"UPDATE conference_registrations SET status='cancelled' WHERE user_id=1",'23514'),
            ('registration dates ordered',"UPDATE conference_registrations SET attendance_end_date='2029-01-01'",'23514'),
            ('duplicate member position',"INSERT INTO conference_member_positions VALUES (1,'主席')",'23505'),
            ('no message target','UPDATE notifications SET task_id=NULL WHERE id=1','23514'),
            ('multiple message targets','UPDATE notifications SET paper_id=1 WHERE id=1','23514'),
            ('message type matches target',"UPDATE notifications SET message_type='decision_published' WHERE id=1",'23514'),
            ('message event deduplication',"INSERT INTO notifications(conference_id,recipient_id,event_key,message_type,title,content,task_id) VALUES (1,2,'task:1:open','task_open','标题','正文',1)",'23505'),
            ('email event deduplication',"INSERT INTO email_tasks(event_key,recipient_email,subject,payload_ciphertext) VALUES ('task:1:open:2','x@example.test','标题',decode('01','hex'))",'23505'),
            ('email success timestamp',"UPDATE email_tasks SET status='sent' WHERE id=1",'23514'),
            ('email sending requires lease',"UPDATE email_tasks SET status='sending' WHERE id=1",'23514'),
            ('email pending requires payload','UPDATE email_tasks SET payload_ciphertext=NULL WHERE id=1','23514'),
            ('session expiry ordered','UPDATE user_sessions SET expires_at=created_at','23514'),
            ('token hash length',"INSERT INTO password_reset_tokens(token_hash,user_id,expires_at) VALUES ('short',1,CURRENT_TIMESTAMP+INTERVAL '1 hour')",'23514'),
            ('referenced user deletion','DELETE FROM users WHERE id=1','23503'),
            ('referenced conference deletion','DELETE FROM conferences WHERE id=1','23503'),
            ('referenced file deletion','DELETE FROM files WHERE id=1','23503'),
            ('referenced reviewer deletion','DELETE FROM conference_reviewers WHERE conference_id=1 AND user_id=2','23503'),
        ]
        for name, statement, code in cases:
            self.reject(name,statement,code)
        assert self.run_sql('SELECT count(*) FROM paper_authors WHERE paper_id=1 AND user_id IS NULL')[0][0] == 2
        assert self.run_sql('SELECT count(*) FROM schedule_events WHERE talk_id IS NULL')[0][0] == 2
        assert self.run_sql('SELECT count(*) FROM conference_members WHERE user_id IS NULL')[0][0] == 2
        self.record('nullable unique fields allow multiple NULL values')
        self.conn.commit()

    def transactions(self) -> None:
        self.conn.commit()
        self.run_sql('CREATE TABLE rollback_probe(id INTEGER PRIMARY KEY)')
        self.conn.rollback()
        assert not self.run_sql("SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=%s AND c.relname='rollback_probe'",(self.schema,))
        self.record('DDL rollback removes an uncommitted table')
        self.run_sql('UPDATE paper_authors SET author_order=author_order+10 WHERE paper_id=1')
        self.run_sql('UPDATE paper_authors SET author_order=14-author_order WHERE paper_id=1')
        assert self.run_sql('SELECT id FROM paper_authors WHERE paper_id=1 ORDER BY author_order') == [(3,),(2,),(1,)]
        self.conn.commit()
        self.record('author order swap via positive temporary range')
        self.run_sql("UPDATE papers SET title_zh='应当回滚' WHERE id=1")
        self.conn.rollback()
        assert self.run_sql('SELECT title_zh FROM papers WHERE id=1')[0][0] == '论文'
        self.record('transaction rollback preserves original paper')
        dimensions=['topic_conformity','topic_coverage','innovation','integrality','literary_presentation','technical_depth','presentation_english','overall_organization']
        self.run_sql('UPDATE initial_reviews SET '+','.join(n+'=1' for n in dimensions)+", recommendation='reject', comments='请完善实验' WHERE task_id=1")
        self.reject('reject review requires reason flag','UPDATE initial_reviews SET submitted_at=CURRENT_TIMESTAMP WHERE task_id=1','23514')
        self.run_sql('UPDATE initial_reviews SET reject_quality=TRUE, submitted_at=CURRENT_TIMESTAMP, published_at=CURRENT_TIMESTAMP WHERE task_id=1')
        self.run_sql("INSERT INTO review_replies(task_id,sender_id,content) VALUES (1,1,'感谢评审，现补充说明。')")
        self.run_sql("INSERT INTO review_reassessments(task_id,recommendation,reason) VALUES (1,'weak_accept','问题已澄清')")
        self.record('complete review, reply and independent reassessment')
        self.run_sql("UPDATE conference_registrations SET status='cancelled',cancelled_at=CURRENT_TIMESTAMP")
        self.run_sql("UPDATE conference_registrations SET status='active',cancelled_at=NULL,updated_at=CURRENT_TIMESTAMP")
        assert self.run_sql('SELECT count(*) FROM conference_registrations')[0][0] == 1
        self.record('cancel and re-register reuse one registration')
        self.run_sql('DELETE FROM conference_members WHERE id=2')
        assert self.run_sql('SELECT count(*) FROM conference_member_positions WHERE member_id=2')[0][0] == 0
        self.record('member deletion cascades only display positions')
        assert self.run_sql("SELECT starts_at = TIMESTAMPTZ '2030-06-01 01:00:00+00' FROM schedule_events WHERE id=1")[0][0]
        self.record('UTC instant equals Asia Shanghai timestamp')
        self.conn.commit()
        # 每张表至少有一条数据，关联与业务快照均可读取。
        names=sorted({row[0] for row in self.catalog['columns']})
        assert all(self.run_sql(sql.SQL('SELECT count(*) FROM {}').format(sql.Identifier(n)))[0][0] > 0 for n in names)
        self.record('all 36 tables accept representative rows')
        self.conn.commit()

    def concurrent_pair(self, name: str, holder_sql: str, worker: Callable[[DatabaseConnection], None]) -> None:
        first = self.connect()
        second = self.connect()
        ready = threading.Event()
        done = threading.Event()
        failures = []
        def run() -> None:
            try:
                ready.set()
                worker(second)
            except Exception as error:
                failures.append(error)
            finally:
                second.rollback()
                second.close()
                done.set()
        try:
            self.run_sql(holder_sql,conn=first)
            thread = threading.Thread(target=run,daemon=True)
            thread.start()
            assert ready.wait(2)
            # 确认第二连接被第一连接的行锁阻塞。
            time.sleep(0.2)
            assert not done.is_set(), 'second transaction did not wait'
            first.commit()
            assert done.wait(10), 'worker timeout'
            thread.join()
            assert not failures, repr(failures)
            self.record(name)
        finally:
            first.rollback()
            first.close()

    def concurrency(self) -> None:
        def capacity(conn: DatabaseConnection) -> None:
            capacity=self.run_sql('SELECT review_capacity FROM conference_reviewers WHERE conference_id=1 AND user_id=3 FOR UPDATE',conn=conn)[0][0]
            used=self.run_sql('SELECT count(*) FROM review_tasks WHERE conference_id=1 AND reviewer_id=3',conn=conn)[0][0]
            assert used == capacity == 1
        # 第一事务占用最后一个名额，第二事务等锁后重新统计。
        self.concurrent_pair('concurrent capacity lock and fresh count',
            "SELECT * FROM conference_reviewers WHERE conference_id=1 AND user_id=3 FOR UPDATE; INSERT INTO review_tasks(conference_id,paper_id,reviewer_id,anonymous_code,assignment_source) VALUES (1,3,3,'R1','auto')",capacity)
        def stale_check(conn: DatabaseConnection) -> None:
            version=self.run_sql('SELECT content_version FROM final_submissions WHERE paper_id=1 FOR UPDATE',conn=conn)[0][0]
            assert version == 2 and version != 1
            assert self.run_sql('SELECT count(*) FROM final_checks WHERE paper_id=1 AND checked_version=%s',(version,),conn)[0][0] == 0
        self.concurrent_pair('stale final check rejected after concurrent revision',
            'UPDATE final_submissions SET content_version=content_version+1 WHERE paper_id=1',stale_check)
        def reset(conn: DatabaseConnection) -> None:
            rows=self.run_sql("UPDATE password_reset_tokens SET used_at=CURRENT_TIMESTAMP WHERE token_hash=%s AND used_at IS NULL AND revoked_at IS NULL AND expires_at>CURRENT_TIMESTAMP RETURNING token_hash",('a'*64,),conn)
            assert rows == []
        self.concurrent_pair('reset token is consumed once across connections',
            "UPDATE password_reset_tokens SET used_at=CURRENT_TIMESTAMP WHERE token_hash='"+'a'*64+"'",reset)
        def file_claim(conn: DatabaseConnection) -> None:
            self.run_sql('SELECT id FROM files WHERE id=12 FOR UPDATE',conn=conn)
            count=self.run_sql('SELECT count(*) FROM paper_attachments WHERE file_id=12',conn=conn)[0][0]
            assert count == 1
        self.concurrent_pair('file lock exposes concurrent use before cleanup',
            'SELECT id FROM files WHERE id=12 FOR UPDATE; INSERT INTO paper_attachments VALUES (1,12)',file_claim)
        self.conn.rollback()

    def finish(self) -> None:
        self.conn.rollback()
        if self.created:
            # 只删除本次随机创建的验证空间。
            assert re.fullmatch(r'verify_[0-9a-f]{32}', self.schema)
            self.run_sql(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(self.schema)))
            self.conn.commit()
        self.conn.close()


def main() -> None:
    parser=argparse.ArgumentParser()
    parser.add_argument('--config',type=Path,required=True,help='本地 psycopg2 连接参数 JSON，不提交密码文件')
    parser.add_argument('--result',type=Path,help='内部验证结果 JSON')
    args=parser.parse_args()
    settings=json.loads(args.config.read_text(encoding='utf-8'))
    verifier=SchemaVerifier(settings)
    try:
        verifier.prepare()
        verifier.fixtures()
        verifier.constraints()
        verifier.transactions()
        verifier.concurrency()
        result={'passed':len(verifier.results),'checks':verifier.results,'catalog':verifier.catalog}
        if args.result:
            args.result.write_text(json.dumps(result,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
        print('ALL CHECKS PASSED:',len(verifier.results))
    finally:
        verifier.finish()


if __name__ == '__main__':
    main()
