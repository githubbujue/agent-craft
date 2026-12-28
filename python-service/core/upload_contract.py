import os
from urllib.parse import urlsplit, unquote

SUPPORTED_EXTENSIONS = frozenset({'.txt', '.md', '.pdf', '.docx', '.csv', '.png', '.jpg',
                                  '.jpeg', '.gif', '.bmp', '.tiff', '.tif'})

class UnsupportedDocument(ValueError):
    pass

class DocumentLimit(ValueError):
    pass

class EmptyDocument(ValueError):
    pass

def document_extension(path: str) -> str:
    if path.startswith(('http://', 'https://')):
        path = unquote(urlsplit(path).path)
    ext = os.path.splitext(path)[1].lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise UnsupportedDocument('unsupported document format')
    return ext

def usable_documents(documents):
    usable = []
    for document in documents:
        metadata = document.metadata or {}
        content = document.page_content or ''
        if metadata.get('error') or (metadata.get('file_type') == 'image' and
                (content.strip() == '图片中未识别到文字' or content.strip().startswith('图片OCR处理失败:'))):
            raise EmptyDocument('OCR failed or no text detected')
        if content.strip():
            usable.append(document)
    if not usable:
        raise EmptyDocument('document contains no indexable text')
    return usable
