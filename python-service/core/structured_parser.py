"""Bounded, local parsers for structured text and per-page evidence."""
import csv,os,subprocess,tempfile,zipfile,time
from pathlib import Path,PurePosixPath
from langchain_core.documents import Document
from core.upload_contract import EmptyDocument,DocumentLimit

MAX_FILE_BYTES=50*1024*1024
MAX_TEXT=2_000_000
MAX_ROWS=5000
MAX_COLS=100
MAX_FIELD=2000
MAX_ROW=10000
MAX_ZIP_ENTRIES=2000
MAX_ZIP_UNCOMPRESSED=100*1024*1024
MAX_ZIP_ENTRY=20*1024*1024
MAX_PAGES=100
MAX_OCR_PAGES=20
MAX_PIXELS=8_000_000
OCR_SECONDS=20
MAX_PDF_SECONDS=120
MAX_PDF_PAGE_STREAM=20*1024*1024


def check_size(path):
    if Path(path).stat().st_size>MAX_FILE_BYTES:raise DocumentLimit('file size limit')


def _document(text,**metadata):
    if len(text)>MAX_ROW and metadata.get('structured_row'):raise DocumentLimit('row text limit')
    return Document(page_content=text,metadata=metadata)


def _bounded(parts):
    if sum(len(d.page_content) for d in parts)>MAX_TEXT:raise DocumentLimit('document text limit')
    return parts


def _row(headers,values):
    if len(values)!=len(headers):raise EmptyDocument('inconsistent number of columns')
    if any(len(value)>MAX_FIELD for value in values):raise DocumentLimit('field length limit')
    return '\n'.join(f'{h}: {v}' for h,v in zip(headers,values))


def parse_csv(path):
    check_size(path);parts=[];total=0
    try:
        with open(path,encoding='utf-8-sig',newline='') as f:
            reader=csv.reader(f,strict=True);headers=next(reader,[])
            headers=[h.strip() for h in headers]
            if not headers or any(not h or '\x00' in h for h in headers) or len(set(h.casefold() for h in headers))!=len(headers):raise EmptyDocument('CSV headers must be nonempty and unique')
            if len(headers)>MAX_COLS or any(len(h)>MAX_FIELD for h in headers):raise DocumentLimit('CSV header limit')
            for number,values in enumerate(reader,1):
                if number>MAX_ROWS:raise DocumentLimit('CSV row count limit')
                if any('\x00' in v for v in values):raise EmptyDocument('invalid CSV text')
                item=_document(f'CSV row {number}\n'+_row(headers,values),source=str(path),file_type='csv',row=number,structured_row=True)
                total+=len(item.page_content)
                if total>MAX_TEXT:raise DocumentLimit('CSV text limit')
                parts.append(item)
    except (UnicodeError,csv.Error) as e:raise EmptyDocument('invalid UTF-8 CSV or quoting') from None
    return parts


def guard_docx(path):
    check_size(path)
    try:
        with zipfile.ZipFile(path) as z:
            infos=z.infolist()
            if len(infos)>MAX_ZIP_ENTRIES:raise DocumentLimit('DOCX entry limit')
            total=0;names=set()
            for i in infos:
                n=i.filename;parts=PurePosixPath(n).parts
                if n in names or n.startswith('/') or '\\' in n or ':' in n or '..' in parts or i.flag_bits&1:raise EmptyDocument('unsafe DOCX package')
                names.add(n);total+=i.file_size
                if i.file_size>MAX_ZIP_ENTRY or total>MAX_ZIP_UNCOMPRESSED or (i.file_size>1024*1024 and i.file_size>1000*max(1,i.compress_size)):raise DocumentLimit('DOCX expanded size limit')
                if n.lower().endswith('vbaproject.bin'):raise EmptyDocument('DOCX macro package unsupported')
            if not {'[Content_Types].xml','word/document.xml'}.issubset(names):raise EmptyDocument('invalid DOCX package')
    except zipfile.BadZipFile:raise EmptyDocument('invalid DOCX package') from None


def parse_docx(path):
    from docx import Document as WordDocument
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    guard_docx(path)
    try:doc=WordDocument(path)
    except Exception:raise EmptyDocument('invalid DOCX content') from None
    result=[];table_no=0;rows=0;total=0
    for block in doc.element.body.iterchildren():
        if block.tag.endswith('}p'):
            text=Paragraph(block,doc).text.strip()
            if text:
                result.append(_document(text,source=str(path),file_type='docx'))
                total+=len(text)
        elif block.tag.endswith('}tbl'):
            table_no+=1;table=Table(block,doc)
            if any(n is not block for n in block.iter() if n.tag.endswith('}tbl')):raise EmptyDocument('nested DOCX tables unsupported')
            if not table.rows:continue
            if len(table.columns)>MAX_COLS:raise DocumentLimit('DOCX column count limit')
            def values(row):
                # Keep grid positions; repeated merged cells retain their column association.
                return [cell.text.strip() for cell in row.cells]
            header=values(table.rows[0])
            if len(header)>MAX_COLS or any(len(h)>MAX_FIELD for h in header):raise DocumentLimit('DOCX header limit')
            # Duplicate/missing heading gets an explicit column number, never drops cell values.
            labels=[h if h and header.count(h)==1 else f'Column {i+1}'+(f' ({h})' if h else '') for i,h in enumerate(header)]
            # A header-less single row still preserves its text.
            if len(table.rows)==1:
                labels=[f'Column {i+1}' for i in range(len(header))];data=table.rows
            else:data=table.rows[1:]
            for number,row in enumerate(data,1):
                rows+=1
                if rows>MAX_ROWS:raise DocumentLimit('DOCX row count limit')
                vals=values(row)
                if len(vals)!=len(labels):raise EmptyDocument('unsupported irregular DOCX table grid')
                item=_document(f'Table {table_no} row {number}\n'+_row(labels,vals),source=str(path),file_type='docx',table=table_no,row=number,structured_row=True)
                result.append(item);total+=len(item.page_content)
                if total>MAX_TEXT:raise DocumentLimit('DOCX text limit')
        if total>MAX_TEXT:raise DocumentLimit('DOCX text limit')
    return result


def _ocr_page(path,number,renderer,deadline=None):
    from PIL import Image
    import pytesseract
    if not renderer or not Path(renderer).is_absolute() or not Path(renderer).is_file():raise EmptyDocument('scanned page requires configured local PDF renderer')
    deadline=deadline or time.monotonic()+2*OCR_SECONDS
    def timeout():
        remaining=deadline-time.monotonic()
        if remaining<=0:raise DocumentLimit('PDF time limit')
        return min(OCR_SECONDS,remaining)
    with tempfile.TemporaryDirectory(prefix='pdf-ocr-') as tmp:
        prefix=Path(tmp)/'page'
        try:
            subprocess.run([renderer,'-f',str(number),'-l',str(number),'-scale-to','2000','-png','-singlefile',str(path),str(prefix)],check=True,timeout=timeout(),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            with Image.open(prefix.with_suffix('.png')) as im:
                if im.width*im.height>MAX_PIXELS:raise DocumentLimit('PDF raster pixel limit')
                return pytesseract.image_to_string(im.convert('L'),lang='chi_sim+eng',config='--psm 3 --oem 3',timeout=timeout()).strip()
        except DocumentLimit:raise
        except Exception:raise EmptyDocument('PDF page OCR failed or timed out') from None


def parse_pdf(path,renderer=None):
    from pypdf import PdfReader
    check_size(path);result=[];ocr_pages=0;total=0;deadline=time.monotonic()+MAX_PDF_SECONDS
    try:
        reader=PdfReader(path)
        if reader.is_encrypted:raise EmptyDocument('encrypted PDF unsupported')
        if len(reader.pages)>MAX_PAGES:raise DocumentLimit('PDF page limit')
        for page_index,page in enumerate(reader.pages):
            if time.monotonic()>deadline:raise DocumentLimit('PDF time limit')
            stream=page.get_contents()
            if stream is not None and len(stream.get_data())>MAX_PDF_PAGE_STREAM:raise DocumentLimit('PDF page content limit')
            text=(page.extract_text() or '').strip();method='text'
            if not text:
                ocr_pages+=1
                if ocr_pages>MAX_OCR_PAGES:raise DocumentLimit('PDF OCR page limit')
                text=_ocr_page(path,page_index+1,renderer,deadline);method='ocr'
            if not text:raise EmptyDocument('PDF page contains no indexable text')
            total+=len(text)
            if total>MAX_TEXT:raise DocumentLimit('PDF text limit')
            result.append(_document(text,source=str(path),file_type='pdf',page=page_index,page_number=page_index+1,parse_method=method))
    except (EmptyDocument,DocumentLimit):raise
    except Exception:raise EmptyDocument('invalid PDF content') from None
    return result
