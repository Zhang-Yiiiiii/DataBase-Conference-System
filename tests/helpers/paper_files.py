from io import BytesIO
from zipfile import ZipFile

from pypdf import PdfWriter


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
