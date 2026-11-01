import pytest
from pydantic import ValidationError

from app.modules.papers.schemas import PaperCreate


def registration() -> PaperCreate:
    """构造正文尚未上传、包含一位通讯作者的有效登记表单。"""
    return PaperCreate.model_validate({
        'paper_type': 'research', 'title_zh': ' 数据库研究 ', 'title_en': 'Database Research',
        'abstract_zh': '摘要', 'abstract_en': 'Abstract',
        'keywords': [
            {'keyword_zh': '数据库', 'keyword_en': 'Database'},
            {'keyword_zh': '索引', 'keyword_en': 'Index'},
            {'keyword_zh': '事务', 'keyword_en': 'Transaction'},
        ],
        'affiliations': [{'client_key': 'unit-1', 'institution': '大学', 'department': '学院', 'postal_code': '510006'}],
        'authors': [{'name': '张三', 'pinyin': 'Zhang San', 'email': ' ZHANG@example.com ',
                     'author_order': 1, 'corresponding_order': 1, 'affiliation_keys': [' unit-1 ']}],
    })


def test_valid_registration_and_independent_lists() -> None:
    """整理空白及邮箱，允许正文后补，每份表单有独立的附件列表。"""
    first = registration()
    second = registration()
    assert first.title_zh == '数据库研究'
    assert first.authors[0].email == 'zhang@example.com'
    assert first.authors[0].affiliation_keys == ['unit-1']
    assert first.body_file_id is None
    first.attachment_file_ids.append('1')
    assert second.attachment_file_ids == []


@pytest.mark.parametrize(('field', 'value'), [
    ('title_zh', '  '), ('title_en', 'x' * 501), ('abstract_zh', 'x' * 10001),
    ('paper_type', 'unknown'), ('authors', []), ('affiliations', []),
    ('submitter_id', '1'), ('paper_number', 'FORGED'), ('conference_id', '1'),
    ('body_file_id', '0'), ('body_file_id', '9223372036854775808'), ('body_file_id', 1),
    ('attachment_file_ids', ['1', '1']), ('attachment_file_ids', ['1', '2', '3', '4', '5', '6']),
])
def test_invalid_registration_fields(field: str, value: object) -> None:
    """拒绝空必填项、非法编号、重复附件及客户端指定的服务端字段。"""
    data = registration().model_dump()
    data[field] = value
    with pytest.raises(ValidationError):
        PaperCreate.model_validate(data)


@pytest.mark.parametrize(('field', 'value'), [
    ('email', 'invalid'), ('author_order', '1'), ('author_order', True),
    ('author_order', 0), ('corresponding_order', 0), ('corresponding_order', None),
    ('affiliation_keys', []), ('affiliation_keys', ['unit-1', 'unit-1']),
    ('affiliation_keys', ['unknown']), ('user_id', '123'),
])
def test_invalid_author(field: str, value: object) -> None:
    """检查作者字段、缺少通讯作者及非法单位关联。"""
    data = registration().model_dump()
    data['authors'][0][field] = value
    with pytest.raises(ValidationError):
        PaperCreate.model_validate(data)


@pytest.mark.parametrize('duplicate', ['email', 'author_order', 'corresponding_order', 'unit', 'keyword', 'file'])
def test_duplicate_relations(duplicate: str) -> None:
    """跨项目查重在完成子模型校验后执行。"""
    data = registration().model_dump()
    if duplicate in {'email', 'author_order', 'corresponding_order'}:
        author = {**data['authors'][0], 'email': 'other@example.com', 'author_order': 2, 'corresponding_order': 2}
        author[duplicate] = data['authors'][0][duplicate]
        if duplicate == 'email':
            author['email'] = 'ZHANG@example.com'
        data['authors'].append(author)
    elif duplicate == 'unit':
        data['affiliations'].append(dict(data['affiliations'][0]))
    elif duplicate == 'keyword':
        data['keywords'][1]['keyword_en'] = ' DATABASE '
    else:
        data['body_file_id'] = '1'
        data['attachment_file_ids'] = ['1']
    with pytest.raises(ValidationError):
        PaperCreate.model_validate(data)


def test_multiple_authors_and_affiliations() -> None:
    """共同第一作者可以有各自署名位置，通讯次序独立，一个作者可关联多个单位。"""
    data = registration().model_dump()
    data['affiliations'].append({**data['affiliations'][0], 'client_key': 'unit-2'})
    data['authors'][0].update(is_co_first=True, corresponding_order=2, affiliation_keys=['unit-1', 'unit-2'])
    data['authors'].append({**data['authors'][0], 'email': 'other@example.com', 'author_order': 2, 'corresponding_order': 1})
    result = PaperCreate.model_validate(data)
    assert [author.corresponding_order for author in result.authors] == [2, 1]


@pytest.mark.parametrize('count', [2, 3, 5, 6])
def test_keyword_count(count: int) -> None:
    """关键词数量仅允许3～5组。"""
    data = registration().model_dump()
    data['keywords'] = [{'keyword_zh': f'词{number}', 'keyword_en': f'Word{number}'} for number in range(count)]
    if 3 <= count <= 5:
        assert len(PaperCreate.model_validate(data).keywords) == count
    else:
        with pytest.raises(ValidationError):
            PaperCreate.model_validate(data)
