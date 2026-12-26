from types import SimpleNamespace
import pytest
from core.upload_contract import document_extension, usable_documents, UnsupportedDocument, EmptyDocument


@pytest.mark.parametrize("filename", ["x.txt", "x.MD", "x.PDF", "x.docx", "x.png", "x.jpg", "x.jpeg", "x.gif", "x.bmp", "x.tiff", "x.tif", "https://example.invalid/a.JPG?signature=synthetic"])
def test_supported_extension(filename):
    assert document_extension(filename)


@pytest.mark.parametrize("filename", ["x.doc", "x.zip", "x.exe", "x", "https://example.invalid/a.doc?x=.txt"])
def test_unsupported_extension(filename):
    with pytest.raises(UnsupportedDocument):
        document_extension(filename)


def doc(content, **metadata):
    return SimpleNamespace(page_content=content, metadata=metadata)


@pytest.mark.parametrize("documents", [[], [doc("  ")], [doc("图片中未识别到文字", file_type="image")], [doc("图片OCR处理失败: synthetic", file_type="image")], [doc("synthetic", error="OCR error")]])
def test_empty_or_ocr_error_never_usable(documents):
    with pytest.raises(EmptyDocument):
        usable_documents(documents)


def test_usable_skips_blank_pages_preserves_content():
    actual = doc("synthetic content")
    assert usable_documents([doc(" "), actual]) == [actual]

def test_parser_ocr_unavailable_and_empty_result(tmp_path, monkeypatch):
    import core.parser as parser_module
    from PIL import Image
    p = tmp_path / "synthetic.png"
    Image.new("RGB", (64, 64), color="white").save(p)
    parser = parser_module.DocumentParser()
    monkeypatch.setattr(parser_module, "tesseract_available", False)
    with pytest.raises(EmptyDocument):
        parser.parse(str(p))
    monkeypatch.setattr(parser_module, "tesseract_available", True)
    monkeypatch.setattr(parser_module.pytesseract, "image_to_string", lambda *args, **kwargs: "")
    with pytest.raises(EmptyDocument):
        parser.parse(str(p))


def test_parser_blank_text_rejected(tmp_path):
    from core.parser import DocumentParser
    p = tmp_path / "synthetic.txt"
    p.write_text("   \n", encoding="utf8")
    with pytest.raises(EmptyDocument):
        DocumentParser().parse(str(p))
