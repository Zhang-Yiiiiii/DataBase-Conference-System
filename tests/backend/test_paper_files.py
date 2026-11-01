from io import BytesIO
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from app.core.errors import BusinessError
from app.modules.files.documents import DocumentValidator, PaperFilePurpose
from app.modules.papers.schemas import PaperDetail
from test_auth import TestEnvironment, environment, ORIGIN, OLD
from test_paper_registration import ready
from test_paper_update import edit_data


def pdf(encrypted: bool = False) -> bytes:
    """生成一页测试PDF，可选加密，用于实际格式校验。"""
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    if encrypted:
        writer.encrypt('test-password')
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def archive(word: bool = False) -> bytes:
    """生成补充材料ZIP或含标准XML结构的DOCX。"""
    output = BytesIO()
    with ZipFile(output, 'w') as package:
        package.writestr('notes.txt', 'Supplement')
        if word:
            package.writestr('[Content_Types].xml', '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
            package.writestr('word/document.xml', '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body/></w:document>')
    return output.getvalue()


@pytest.mark.parametrize('name,content,purpose', [
    ('paper.pdf', b'not a pdf', 'body'), ('paper.pdf', pdf(True), 'body'),
    ('paper.zip', archive(), 'body'), ('extra.docx', archive(), 'attachment'),
    ('extra.doc', b'not word', 'attachment'), ('extra.zip', b'not zip', 'attachment'),
    ('extra.png', pdf(), 'attachment'), ('extra.pdf', b'x' * (10 * 1024 * 1024 + 1), 'attachment'),
    ('paper.pdf', b'x' * (20 * 1024 * 1024 + 1), 'body'),
], ids=['fake-pdf', 'encrypted-pdf', 'body-zip', 'fake-docx', 'fake-doc', 'fake-zip', 'fake-image', 'large-attachment', 'large-body'])
def test_invalid_documents(name: str, content: bytes, purpose: PaperFilePurpose) -> None:
    """拒绝改后缀、加密正文、错误用途和超限内容。"""
    with pytest.raises(BusinessError):
        DocumentValidator().validate(name, content, purpose)


def test_upload_save_replace_and_cleanup(environment: TestEnvironment) -> None:
    """文件先暂存，保存关联；冲突回滚关联，替换后旧文件到期清理。"""
    app, client, database, _ = environment
    conference_id, data = ready(environment)
    headers = {**ORIGIN, 'X-CSRF-Token': client.get('/api/auth/session').json()['csrf_token']}
    upload = f'/api/conferences/{conference_id}/paper-files'
    assert client.post(upload + '?purpose=body', headers=ORIGIN, files={'file': ('paper.pdf', pdf())}).status_code == 403
    body = client.post(upload + '?purpose=body', headers=headers, files={'file': ('paper.pdf', pdf())})
    assert body.status_code == 201, body.text
    file_id = body.json()['id']
    assert 'storage_key' not in body.json()
    url = f'/api/files/{file_id}/content'
    assert client.get(url).content == pdf()
    assert client.get(url, headers={'Range': 'bytes=0-4'}).content == b'%PDF-'
    assert client.head(url).status_code == 200
    with TestClient(app) as visitor:
        assert visitor.get(url).status_code == 403
    # ZIP容器包含生成时间，下载应与上传的同一份字节比较。
    word_content = archive(True)
    extra = client.post(upload + '?purpose=attachment', headers=headers, files={'file': ('extra.docx', word_content)})
    assert extra.status_code == 201, extra.text
    extra_id = extra.json()['id']
    downloaded = client.get(f'/api/files/{extra_id}/content')
    assert downloaded.headers['content-disposition'].startswith('attachment')
    assert downloaded.content == word_content
    zip_content = archive()
    zipped = client.post(upload + '?purpose=attachment', headers=headers, files={'file': ('extra.zip', zip_content)})
    assert zipped.status_code == 201, zipped.text
    zip_id = zipped.json()['id']
    zip_download = client.get(f'/api/files/{zip_id}/content')
    assert zip_download.headers['content-disposition'].startswith('attachment')
    assert zip_download.content == zip_content
    data.body_file_id = file_id
    data.attachment_file_ids = [extra_id, zip_id]
    saved = client.post(f'/api/conferences/{conference_id}/papers', headers=headers, json=data.model_dump())
    assert saved.status_code == 201, saved.text
    detail = PaperDetail.model_validate(saved.json())
    assert detail.body_file is not None and detail.body_file.original_name == 'paper.pdf'
    assert detail.attachments[0].id == extra_id
    # 已关联文件不能复用于另一篇论文。
    assert client.post(f'/api/conferences/{conference_id}/papers', headers=headers, json=data.model_dump()).status_code == 409
    replacement = client.post(upload + f'?purpose=body&paper_id={detail.id}', headers=headers, files={'file': ('new.pdf', pdf())})
    assert replacement.status_code == 201, replacement.text
    new_id = replacement.json()['id']
    changed = edit_data(detail)
    changed.body_file_id = new_id
    changed.attachment_file_ids = []
    paper_url = f'/api/papers/{detail.id}'
    assert client.put(paper_url, headers={**headers, 'If-Match': '"old"'}, json=changed.model_dump()).status_code == 409
    assert client.get(paper_url).json()['body_file_id'] == file_id
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT cleanup_after IS NOT NULL FROM files WHERE id=%s', (new_id,))
            assert cursor.fetchone() == (True,)
    updated = client.put(paper_url, headers={**headers, 'If-Match': saved.headers['etag']}, json=changed.model_dump())
    assert updated.status_code == 200, updated.text
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT cleanup_after IS NULL FROM files WHERE id=%s', (new_id,))
            assert cursor.fetchone() == (True,)
            cursor.execute("UPDATE files SET cleanup_after=clock_timestamp()-INTERVAL '1 hour' WHERE id IN (%s,%s,%s,%s)", (file_id, extra_id, zip_id, new_id))
    assert app.state.file_service.cleanup_unused() == 3
    assert client.get(url).status_code == 404
    assert client.get(f'/api/files/{new_id}/content').content == pdf()


def test_deadline_and_file_ownership(environment: TestEnvironment) -> None:
    """摘要截止后只允许已有论文补交；正文截止后保存和上传均停止。"""
    app, client, database, user_id = environment
    conference_id, data = ready(environment)
    headers = {**ORIGIN, 'X-CSRF-Token': client.get('/api/auth/session').json()['csrf_token']}
    saved = client.post(f'/api/conferences/{conference_id}/papers', headers=headers, json=data.model_dump())
    detail = PaperDetail.model_validate(saved.json())
    upload = f'/api/conferences/{conference_id}/paper-files?purpose=body'
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE conferences SET abstract_due_at=clock_timestamp()-INTERVAL '1 hour' WHERE id=%s", (conference_id,))
            cursor.execute("INSERT INTO users(email,password_hash,must_change_password) SELECT 'other@example.com',password_hash,FALSE FROM users WHERE id=%s RETURNING id", (user_id,))
            row = cursor.fetchone()
            assert row is not None
            other_id = row[0]
    assert client.post(upload, headers=headers, files={'file': ('paper.pdf', pdf())}).status_code == 409
    staged = client.post(upload + f'&paper_id={detail.id}', headers=headers, files={'file': ('paper.pdf', pdf())})
    assert staged.status_code == 201, staged.text
    file_id = staged.json()['id']
    changed = edit_data(detail)
    changed.body_file_id = file_id
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE files SET uploaded_by=%s WHERE id=%s', (other_id, file_id))
    assert client.put(f'/api/papers/{detail.id}', headers={**headers, 'If-Match': saved.headers['etag']}, json=changed.model_dump()).status_code == 403
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE files SET uploaded_by=%s WHERE id=%s', (user_id, file_id))
            cursor.execute("UPDATE conferences SET paper_due_at=clock_timestamp()-INTERVAL '30 minutes' WHERE id=%s", (conference_id,))
    assert client.put(f'/api/papers/{detail.id}', headers={**headers, 'If-Match': saved.headers['etag']}, json=changed.model_dump()).status_code == 409
    assert client.post(upload + f'&paper_id={detail.id}', headers=headers, files={'file': ('paper.pdf', pdf())}).status_code == 409
    assert client.get(f'/api/papers/{detail.id}').json()['body_file_id'] is None


def test_linked_file_access(environment: TestEnvironment) -> None:
    """会议公开不公开论文；审稿任务发布且开始后开放，撤稿后收回访问。"""
    app, client, database, user_id = environment
    conference_id, data = ready(environment)
    headers = {**ORIGIN, 'X-CSRF-Token': client.get('/api/auth/session').json()['csrf_token']}
    staged = client.post(f'/api/conferences/{conference_id}/paper-files?purpose=body', headers=headers, files={'file': ('paper.pdf', pdf())})
    assert staged.status_code == 201, staged.text
    data.body_file_id = staged.json()['id']
    saved = client.post(f'/api/conferences/{conference_id}/papers', headers=headers, json=data.model_dump())
    assert saved.status_code == 201, saved.text
    paper_id = saved.json()['id']
    url = f'/api/files/{data.body_file_id}/content'
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("INSERT INTO users(email,password_hash,must_change_password,is_platform_admin) SELECT 'reviewer@example.com',password_hash,FALSE,TRUE FROM users WHERE id=%s RETURNING id", (user_id,))
            row = cursor.fetchone()
            assert row is not None
            reviewer_id = row[0]
            cursor.execute('INSERT INTO conference_reviewers(conference_id,user_id) VALUES (%s,%s)', (conference_id, reviewer_id))
            cursor.execute('INSERT INTO review_assignment_plans(conference_id) VALUES (%s)', (conference_id,))
            cursor.execute("INSERT INTO review_tasks(conference_id,paper_id,reviewer_id,anonymous_code,assignment_source) VALUES (%s,%s,%s,'R1','auto')", (conference_id, paper_id, reviewer_id))
    with TestClient(app) as reviewer:
        assert reviewer.post('/api/auth/login', headers=ORIGIN, json={'email': 'reviewer@example.com', 'password': OLD}).status_code == 200
        assert reviewer.get(url).status_code == 403
        with database.transaction() as connection:
            with connection.cursor() as cursor:
                cursor.execute("UPDATE review_tasks SET published_at=clock_timestamp()-INTERVAL '2 seconds' WHERE paper_id=%s", (paper_id,))
        assert reviewer.get(url).status_code == 403
        with database.transaction() as connection:
            with connection.cursor() as cursor:
                cursor.execute("UPDATE conferences SET abstract_due_at=clock_timestamp()-INTERVAL '3 hours',paper_due_at=clock_timestamp()-INTERVAL '2 hours',review_starts_at=clock_timestamp()-INTERVAL '1 hour' WHERE id=%s", (conference_id,))
        opened = reviewer.get(url)
        assert opened.status_code == 200, opened.text
        with database.transaction() as connection:
            with connection.cursor() as cursor:
                cursor.execute("UPDATE papers SET withdrawn_at=clock_timestamp(),withdrawal_reason='测试撤稿' WHERE id=%s", (paper_id,))
        assert reviewer.get(url).status_code == 403
        assert client.get(url).status_code == 200
        with database.transaction() as connection:
            with connection.cursor() as cursor:
                cursor.execute('INSERT INTO conference_admins(conference_id,user_id) VALUES (%s,%s)', (conference_id, reviewer_id))
        assert reviewer.get(url).status_code == 200
