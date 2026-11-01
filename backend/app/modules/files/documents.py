from io import BytesIO
from pathlib import Path
from typing import Literal
from zipfile import ZipFile, BadZipFile
from xml.etree import ElementTree

import olefile
from PIL import Image
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from app.core.errors import BusinessError

PaperFilePurpose = Literal['body', 'attachment']
BODY_MAX_BYTES = 20 * 1024 * 1024
ATTACHMENT_MAX_BYTES = 10 * 1024 * 1024


class DocumentValidator:
    def validate(self, name: str, content: bytes, purpose: Literal['body', 'attachment', 'slides', 'announcement', 'resource']) -> str:
        """按用途检查大小、扩展名和实际格式，返回文件类型。

        name为原文件名，content为限量读取的内容，purpose决定业务用途。
        正文为20MB以内PDF；补充材料为10MB以内PDF/Word/图片/ZIP；讲稿为10MB以内PPT/PPTX/PDF。
        ZIP只检查容器结构，不解压；Word不提供服务器转换或在线执行。
        """
        limit = BODY_MAX_BYTES if purpose == 'body' else ATTACHMENT_MAX_BYTES
        if not content or len(content) > limit:
            raise BusinessError('INVALID_FILE_SIZE', f'文件不能为空，大小不能超过{limit // 1024 // 1024}MB', 422)
        extension = Path(name).suffix.lower().lstrip('.')
        allowed = {'pdf'} if purpose in {'body','announcement'} else {'pdf','ppt','pptx'} if purpose == 'slides' else {'pdf','doc','docx','png','jpg','jpeg','zip','ppt','pptx'} if purpose == 'resource' else {'pdf', 'doc', 'docx', 'png', 'jpg', 'jpeg', 'zip'}
        if extension not in allowed:
            message = '讲稿支持PPT、PPTX和PDF' if purpose == 'slides' else '正文仅支持PDF；补充材料支持PDF、DOC、DOCX、PNG、JPEG和ZIP'
            raise BusinessError('INVALID_DOCUMENT_TYPE', message, 422)
        try:
            if extension == 'pdf':
                if not content.startswith(b'%PDF-'):
                    raise ValueError('PDF文件头不正确')
                reader = PdfReader(BytesIO(content))
                if reader.is_encrypted or len(reader.pages) == 0:
                    raise ValueError('PDF不能加密或没有页面')
            elif extension in {'doc','ppt'}:
                with olefile.OleFileIO(BytesIO(content)) as document:
                    if not document.exists('WordDocument' if extension == 'doc' else 'PowerPoint Document'):
                        raise ValueError('文档结构不匹配')
            elif extension in {'docx', 'pptx', 'zip'}:
                with ZipFile(BytesIO(content)) as archive:
                    if extension in {'docx','pptx'}:
                        for part in ('[Content_Types].xml', 'word/document.xml' if extension == 'docx' else 'ppt/presentation.xml'):
                            info = archive.getinfo(part)
                            if info.file_size > 5 * 1024 * 1024:
                                raise ValueError('文档结构文件过大')
                            ElementTree.fromstring(archive.read(part))
            else:
                with Image.open(BytesIO(content)) as picture:
                    if picture.format != ('PNG' if extension == 'png' else 'JPEG'):
                        raise ValueError('图片格式不匹配')
                    picture.verify()
                with Image.open(BytesIO(content)) as picture:
                    picture.load()
        except (ValueError, OSError, KeyError, BadZipFile, PyPdfError, ElementTree.ParseError,
                Image.DecompressionBombError, RuntimeError, NotImplementedError):
            raise BusinessError('INVALID_DOCUMENT', '文件无法读取或格式不匹配；PDF须包含页面且不能加密', 422) from None
        return extension
