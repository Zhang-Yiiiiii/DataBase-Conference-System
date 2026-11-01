from pathlib import Path

import psycopg2
from psycopg2 import sql
import pytest

from app.modules.papers.repository import PaperRepository
from app.modules.papers.schemas import PaperCreate
from test_auth import TestEnvironment, environment
from test_conference_timeline import prepare
from test_paper_schemas import registration


def paper_data() -> PaperCreate:
    """创建两位作者、两个单位及边界长度中文字段，第二位作者尚未注册。"""
    data = registration().model_dump()
    data['title_zh'] = '文' * 500
    data['affiliations'][0]['institution'] = '校' * 200
    data['affiliations'].append({**data['affiliations'][0], 'client_key': 'unit-2'})
    data['authors'][0].update(email='learner@example.com', name='张' * 100, affiliation_keys=['unit-1', 'unit-2'])
    data['authors'].append({**data['authors'][0], 'email': 'unregistered@example.com', 'author_order': 2,
                            'corresponding_order': None, 'affiliation_keys': ['unit-2']})
    data['keywords'][0]['keyword_zh'] = '词' * 100
    return PaperCreate.model_validate(data)


def test_registration_repository_persistence(environment: TestEnvironment) -> None:
    """保存整份登记并用另一个连接检查，包含单位映射、未注册作者及正文后补。"""
    _, _, database, user_id = environment
    conference_id, _ = prepare(environment)
    repository = PaperRepository()
    data = paper_data()
    with database.transaction() as connection:
        paper_id = repository.create(connection, conference_id, user_id, 'TEST001', data)
        units = repository.create_affiliations(connection, paper_id, data.affiliations)
        assert set(units) == {'unit-1', 'unit-2'} and len(set(units.values())) == 2
        repository.create_authors(connection, paper_id, data.authors, units, {'learner@example.com': user_id})
        repository.create_keywords(connection, paper_id, data.keywords)
        repository.create_attachments(connection, paper_id, [])
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT title_zh,body_file_id,eligibility FROM papers WHERE id=%s', (paper_id,))
            assert cursor.fetchone() == ('文' * 500, None, 'pending')
            cursor.execute('SELECT user_id,author_order FROM paper_authors WHERE paper_id=%s ORDER BY author_order', (paper_id,))
            assert cursor.fetchall() == [(user_id, 1), (None, 2)]
            cursor.execute('''SELECT a.author_order, r.affiliation_id FROM paper_author_affiliations r
                JOIN paper_authors a ON a.id=r.author_id WHERE r.paper_id=%s ORDER BY a.author_order,r.affiliation_id''', (paper_id,))
            assert cursor.fetchall() == [(1, units['unit-1']), (1, units['unit-2']), (2, units['unit-2'])]
            cursor.execute('SELECT keyword_en,normalized_en FROM paper_keywords WHERE paper_id=%s ORDER BY normalized_en', (paper_id,))
            assert cursor.fetchall() == [('Database', 'database'), ('Index', 'index'), ('Transaction', 'transaction')]


def test_last_write_failure_rolls_back_all(environment: TestEnvironment) -> None:
    """最后的附件关联失败时，之前的论文、作者、单位和关键词全部回滚。"""
    _, _, database, user_id = environment
    conference_id, _ = prepare(environment)
    repository = PaperRepository()
    data = paper_data()
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('''INSERT INTO files(original_name,storage_key,file_type,size_bytes,uploaded_by)
                VALUES ('extra.pdf','test-extra.pdf','pdf',100,%s) RETURNING id''', (user_id,))
            row = cursor.fetchone()
            assert row is not None
            file_id = str(row[0])
    with pytest.raises(psycopg2.IntegrityError):
        with database.transaction() as connection:
            paper_id = repository.create(connection, conference_id, user_id, 'ROLLBACK001', data)
            units = repository.create_affiliations(connection, paper_id, data.affiliations)
            repository.create_authors(connection, paper_id, data.authors, units, {'learner@example.com': user_id})
            repository.create_keywords(connection, paper_id, data.keywords)
            repository.create_attachments(connection, paper_id, [file_id])
            # 故意再次写入同一附件，触发数据库唯一约束
            repository.create_attachments(connection, paper_id, [file_id])
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            for table in ['papers', 'paper_affiliations', 'paper_authors', 'paper_author_affiliations', 'paper_keywords', 'paper_attachments']:
                cursor.execute(sql.SQL('SELECT COUNT(*) FROM {}').format(sql.Identifier(table)))
                assert cursor.fetchone() == (0,)
            # 上传文件是先前独立事务的结果，登记失败不删除它
            cursor.execute('SELECT COUNT(*) FROM files')
            assert cursor.fetchone() == (1,)


def test_character_length_migration_preserves_existing_data(environment: TestEnvironment) -> None:
    """模拟旧字段定义再升级，验证已有数据保留且中文边界能写入。"""
    _, _, database, user_id = environment
    conference_id, _ = prepare(environment)
    repository = PaperRepository()
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('ALTER TABLE papers ALTER COLUMN title_zh TYPE VARCHAR(500)')
        paper_id = repository.create(connection, conference_id, user_id, 'OLD001', registration())
    migration = (Path(__file__).resolve().parents[2] / 'database/006_paper_character_lengths.sql').read_text(encoding='utf-8')
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute(migration)
            cursor.execute('SELECT title_zh FROM papers WHERE id=%s', (paper_id,))
            assert cursor.fetchone() == ('数据库研究',)
        repository.create(connection, conference_id, user_id, 'NEW001', paper_data())
