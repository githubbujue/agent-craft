from pathlib import Path
import json,shutil,subprocess,zipfile
import pytest
from core import structured_parser as sp
from core.upload_contract import EmptyDocument,DocumentLimit,document_extension
from core.parser import DocumentParser

FIX=Path(__file__).parent/'fixtures/p3'

def test_csv_exact_association_and_indices():
    chunks=DocumentParser().parse(str(FIX/'p3_inventory.csv'))
    assert len(chunks)==2
    assert 'asset_code: CC-P3-CSV-41\nzone: East, wing\nretention_days: 17\nnotes: First line\nSecond line' in chunks[0].page_content
    assert 'asset_code: CC-P3-CSV-42\nzone: West wing\nretention_days: 29' in chunks[1].page_content
    assert [x.metadata['chunk_index'] for x in chunks]==[0,1]
    assert [x.metadata['row'] for x in chunks]==[1,2]
    assert document_extension('X.CSV')=='.csv'

@pytest.mark.parametrize('name',['bad_columns.csv','bad_encoding.csv','bad_header.csv','bad_quotes.csv','empty_header.csv'])
def test_malformed_csv(name):
    with pytest.raises(EmptyDocument):DocumentParser().parse(str(FIX/name))

@pytest.mark.parametrize('limit,value',[('MAX_ROWS',1),('MAX_COLS',3),('MAX_FIELD',4),('MAX_TEXT',20),('MAX_FILE_BYTES',20)])
def test_csv_limits(monkeypatch,limit,value):
    monkeypatch.setattr(sp,limit,value)
    with pytest.raises(DocumentLimit):sp.parse_csv(FIX/'p3_inventory.csv')

def test_docx_association_and_order():
    chunks=DocumentParser().parse(str(FIX/'p3_quality.docx'))
    assert any('CC-P3-DOCX-10' in d.page_content for d in chunks[:2])
    rows=[d for d in chunks if d.metadata.get('structured_row')]
    assert len(rows)==2
    assert 'dispatch_code: CC-P3-DOCX-41\ninspection_minutes: 12\nsample_count: 4\nresponsible_team: North desk' in rows[0].page_content
    assert 'dispatch_code: CC-P3-DOCX-42\ninspection_minutes: 35\nsample_count: 9\nresponsible_team: South desk' in rows[1].page_content
    assert 'CC-P3-DOCX-99' in chunks[-1].page_content
    assert [d.metadata['chunk_index'] for d in chunks]==list(range(len(chunks)))

@pytest.mark.parametrize('limit,value',[('MAX_ZIP_ENTRIES',1),('MAX_ZIP_ENTRY',16),('MAX_ZIP_UNCOMPRESSED',32),('MAX_COLS',3),('MAX_ROWS',1)])
def test_docx_limits(monkeypatch,limit,value):
    monkeypatch.setattr(sp,limit,value)
    with pytest.raises(DocumentLimit):sp.parse_docx(FIX/'p3_quality.docx')

def test_docx_bad_zip(tmp_path):
    p=tmp_path/'bad.docx';p.write_bytes(b'not zip')
    with pytest.raises(EmptyDocument):sp.parse_docx(p)
    with zipfile.ZipFile(p,'w') as f:f.writestr('../unsafe.xml','fake')
    with pytest.raises(EmptyDocument):sp.parse_docx(p)

def test_pdf_scanned_no_renderer_no_partial(monkeypatch):
    monkeypatch.delenv('PDFTOPPM_PATH',raising=False)
    with pytest.raises(EmptyDocument,match='renderer'):DocumentParser().parse(str(FIX/'p3_mixed.pdf'))

def test_pdf_page_limit(monkeypatch):
    monkeypatch.setattr(sp,'MAX_PAGES',1)
    with pytest.raises(DocumentLimit):sp.parse_pdf(FIX/'p3_mixed.pdf')

def test_pdf_ocr_timeout(monkeypatch):
    monkeypatch.setattr(sp.subprocess,'run',lambda *a,**k: (_ for _ in ()).throw(subprocess.TimeoutExpired('fake',1)))
    with pytest.raises(EmptyDocument,match='timed out'):sp._ocr_page(FIX/'p3_mixed.pdf',2,str(Path(__file__).resolve()))

def test_pdf_real_ocr_optional(monkeypatch):
    renderer=shutil.which('pdftoppm')
    from core.parser import tesseract_available
    if not renderer or not tesseract_available:pytest.skip('local PDF OCR tools unavailable')
    monkeypatch.setenv('PDFTOPPM_PATH',renderer)
    parser=DocumentParser();splitter=parser.chunker.splitter
    chunks=parser.parse(str(FIX/'p3_mixed.pdf'))
    assert any('CC-P3-PDF-41' in d.page_content and d.metadata['page_number']==1 and d.metadata['parse_method']=='text' for d in chunks)
    assert any('CC-P3-PDF-42' in d.page_content and '37 days' in d.page_content and d.metadata['page_number']==2 and d.metadata['parse_method']=='ocr' for d in chunks)
    assert [d.metadata['chunk_index'] for d in chunks]==list(range(len(chunks)))
    assert parser.chunker.splitter is splitter

@pytest.mark.parametrize('name',['x.xlsx','x.pptx'])
def test_other_formats_still_unsupported(name):
    from core.upload_contract import UnsupportedDocument
    with pytest.raises(UnsupportedDocument):document_extension(name)

