import pytest

from app.core.errors import BusinessError
from app.modules.files.documents import DocumentValidator, PaperFilePurpose
from tests.helpers.paper_files import archive, pdf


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
