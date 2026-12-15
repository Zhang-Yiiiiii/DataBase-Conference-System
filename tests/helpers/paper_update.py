from app.modules.papers.schemas import PaperDetail, PaperUpdate


def edit_data(detail: PaperDetail) -> PaperUpdate:
    """模拟前端保留持久ID、转换单位引用的完整编辑表单。"""
    return PaperUpdate.model_validate({
        'paper_type': detail.paper_type, 'title_zh': detail.title_zh, 'title_en': detail.title_en,
        'abstract_zh': detail.abstract_zh, 'abstract_en': detail.abstract_en,
        'keywords': [keyword.model_dump() for keyword in detail.keywords],
        'affiliations': [{**unit.model_dump(), 'client_key': f'u-{unit.id}'} for unit in detail.affiliations],
        'authors': [{**author.model_dump(exclude={'affiliation_ids'}), 'affiliation_keys': [f'u-{value}' for value in author.affiliation_ids]}
                    for author in detail.authors],
        'body_file_id': detail.body_file_id, 'attachment_file_ids': detail.attachment_file_ids,
    })
