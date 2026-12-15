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
