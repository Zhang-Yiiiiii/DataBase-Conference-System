"""使用独立数据库结构和真实HTTP验证课程规模，结束后清理测试数据。"""
from concurrent.futures import ThreadPoolExecutor
from collections.abc import Callable, Generator
from inspect import unwrap
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Thread
from time import perf_counter, sleep
from typing import cast
import json
import math
import os
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT/'backend'), str(ROOT/'tests/backend')]
os.environ['TEST_DB_CONFIG'] = str(ROOT/'database/connection.local.json')
import httpx
import uvicorn
from test_auth import environment, TestEnvironment, OLD, ORIGIN
from test_paper_registration import ready
from test_paper_lifecycle import expire
from test_paper_files import pdf
from test_reviewers import form
from app.modules.reviewers.schemas import ReviewerProfileUpdate, ReviewerKeyword


def main() -> None:
    """准备100论文、30审稿人、200账号，10个用户并行执行读写。"""
    with TemporaryDirectory(prefix='conference-load-') as folder:
        # 复用集成测试的隔离环境，直接调用去除pytest包装后的生成器。
        create_environment = cast(Callable[[Path], Generator[TestEnvironment, None, None]], unwrap(environment))
        fixture = create_environment(Path(folder))
        env = next(fixture)
        app, _, database, owner = env
        server = None
        thread = None
        clients: list[httpx.Client] = []
        try:
            cid, model = ready(env)
            with database.transaction() as connection:
                with connection.cursor() as cursor:
                    cursor.execute((ROOT/'database/002_indexes.sql').read_text(encoding='utf-8'))
                    cursor.execute('SELECT password_hash FROM users WHERE id=%s', (owner,))
                    row = cursor.fetchone()
                    assert row is not None
                    password_hash = row[0]
                    for i in range(199):
                        cursor.execute('INSERT INTO users(email,password_hash,must_change_password,name,email_verified_at) VALUES (%s,%s,FALSE,%s,clock_timestamp())', (f'load{i}@example.com', password_hash, f'测试用户{i}'))
            for i in range(100):
                file = app.state.paper_service.upload_file(cid, owner, 'body', f'paper-{i}.pdf', BytesIO(pdf()))
                data = model.model_copy(update={'body_file_id':file.id, 'title_zh':f'规模测试论文{i}'})
                app.state.paper_service.register(cid, owner, data)
            for i in range(30):
                reviewer = app.state.reviewer_service.add(cid, owner, form(f'load{i}@example.com'))
                uid = int(reviewer.reviewer.user_id)
                current = app.state.reviewer_service.profile(cid, uid)
                update = ReviewerProfileUpdate(review_capacity=10, keywords=[ReviewerKeyword(keyword_zh='数据库', keyword_en='Database')])
                app.state.reviewer_service.update_profile(cid, uid, update, app.state.reviewer_service.profile_etag(cid,uid,current))
            expire(env,cid)
            plan = app.state.assignment_service.get_plan(cid,owner)
            start = perf_counter()
            plan = app.state.assignment_service.generate(cid,owner,plan.etag)
            generation = perf_counter()-start
            assert len(plan.tasks)==300 and not plan.shortages
            print('prepared: 200 accounts, 100 papers, 30 reviewers, 300 assignments',flush=True)
            server = uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=18001,log_level='error',lifespan='off'))
            thread = Thread(target=server.run,daemon=True)
            thread.start()
            for _ in range(100):
                if server.started:
                    break
                sleep(.05)
            assert server.started
            sessions: list[tuple[httpx.Client,str]] = []
            for i in range(10):
                client = httpx.Client(base_url='http://127.0.0.1:18001',timeout=30,trust_env=False)
                clients.append(client)
                response = client.post('/api/auth/login',headers=ORIGIN,json={'email':f'load{30+i}@example.com','password':OLD})
                assert response.status_code==200, response.text
                sessions.append((client,response.json()['csrf_token']))
            barrier = Barrier(10)
            def run_user(index: int) -> list[tuple[str,float,int]]:
                """每个账号独立会话；每轮同步开始，记录真实HTTP耗时及状态。"""
                client,csrf = sessions[index]
                values: list[tuple[str,float,int]] = []
                for turn in range(10):
                    barrier.wait(timeout=30)
                    for path in ('/api/conferences',f'/api/conferences/{cid}','/api/me'):
                        started=perf_counter()
                        result=client.get(path)
                        values.append((path,perf_counter()-started,result.status_code))
                        assert result.status_code==200,result.text
                    etag=result.headers['etag']
                    started=perf_counter()
                    result=client.put('/api/me',headers={**ORIGIN,'X-CSRF-Token':csrf,'If-Match':etag},json={'name':f'并发用户{index}','phone':'13800000000','biography':f'第{turn}次保存'})
                    values.append(('PUT /api/me',perf_counter()-started,result.status_code))
                    assert result.status_code==200,result.text
                return values
            start=perf_counter()
            with ThreadPoolExecutor(max_workers=10) as executor:
                results=[row for rows in executor.map(run_user,range(10)) for row in rows]
            elapsed=perf_counter()-start
            times=sorted(row[1] for row in results)
            report={'accounts':200,'papers':100,'reviewers':30,'assignments':300,'concurrent_users':10,'requests':len(times),'success':sum(row[2]==200 for row in results),'p95_seconds':times[math.ceil(.95*len(times))-1],'max_seconds':max(times),'under_2s_fraction':sum(t<2 for t in times)/len(times),'elapsed_seconds':elapsed,'assignment_generation_seconds':generation,'scope':'真实HTTP：会议列表、会议详情、个人资料读取与并发保存；不含登录、上传和分配生成耗时'}
            output = ROOT/'.agent/work/acceptance/load-result.json'
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
            print(json.dumps(report,ensure_ascii=False),flush=True)
        finally:
            for client in clients:
                client.close()
            if server:
                server.should_exit=True
            if thread:
                thread.join(timeout=15)
            fixture.close()


if __name__=='__main__':
    main()
