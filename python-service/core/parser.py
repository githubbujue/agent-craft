import os
import requests
import tempfile
import logging
from typing import List
from langchain_community.document_loaders import PyPDFLoader, Docx2txtLoader, TextLoader, UnstructuredMarkdownLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_core.documents import Document
from PIL import Image
import pytesseract
from core.text_splitter import AdaptiveChunker, create_chunker
from core.config import config
from core.upload_contract import document_extension, usable_documents, EmptyDocument, DocumentLimit
from core.structured_parser import parse_csv, parse_docx, parse_pdf, check_size, MAX_FILE_BYTES

# 配置日志
logger = config.logger

# 全局变量，标记Tesseract是否可用
tesseract_available = False

# 动态配置Tesseract路径
def setup_tesseract():
    """动态配置Tesseract路径，支持多种安装位置"""
    global tesseract_available
    # 从环境变量读取Tesseract路径
    env_tesseract_path = os.getenv("TESSERACT_PATH")
    possible_paths = []
    
    # 如果环境变量设置了路径，优先使用
    if env_tesseract_path:
        possible_paths.append(env_tesseract_path)
    
    # 添加默认路径
    possible_paths.extend([
        r'C:/Program Files/Tesseract-OCR/tesseract.exe',  # 默认安装路径
        r'C:/Program Files (x86)/Tesseract-OCR/tesseract.exe',  # 32位安装路径
        r'E:/Tesseract-OCR/tesseract.exe',  # E盘安装路径
        '/usr/bin/tesseract',  # Linux/Mac
        '/usr/local/bin/tesseract',  # Linux/Mac alternative
    ])

    for path in possible_paths:
        if os.path.exists(path):
            pytesseract.pytesseract.tesseract_cmd = path
            logger.info(f"Tesseract found at: {path}")

            # 检查语言包
            tessdata_dir = os.path.join(os.path.dirname(path), 'tessdata')
            if os.path.exists(tessdata_dir):
                logger.info(f"Tessdata directory: {tessdata_dir}")
                # 检查中文语言包
                chi_sim_path = os.path.join(tessdata_dir, 'chi_sim.traineddata')
                eng_path = os.path.join(tessdata_dir, 'eng.traineddata')

                if os.path.exists(chi_sim_path):
                    logger.info("Chinese language pack found: chi_sim.traineddata")
                else:
                    logger.warning("Chinese language pack (chi_sim.traineddata) not found!")

                if os.path.exists(eng_path):
                    logger.info("English language pack found: eng.traineddata")
                else:
                    logger.warning("English language pack (eng.traineddata) not found!")
            tesseract_available = True
            return

    logger.error("Tesseract not found in any known location!")
    # 如果找不到，尝试使用系统PATH
    try:
        pytesseract.get_tesseract_version()
        logger.info("Tesseract found in system PATH")
        tesseract_available = True
    except Exception as e:
        logger.error(f"Tesseract not found: {e}")
        logger.warning("Tesseract OCR not installed. Image OCR functionality will be disabled.")
        tesseract_available = False

# 初始化Tesseract
setup_tesseract()

class DocumentParser:
    def __init__(self):
        # 从配置管理模块读取切分配置
        chunk_size = config.CHUNK_SIZE
        chunk_overlap = config.CHUNK_OVERLAP
        min_chunk_size = config.MIN_CHUNK_SIZE
        chunk_strategy = config.CHUNK_STRATEGY

        # 使用自适应切分器
        self.chunker = create_chunker({
            "chunk_size": chunk_size,
            "chunk_overlap": chunk_overlap,
            "min_chunk_size": min_chunk_size,
            "strategy": chunk_strategy
        })

        logger.info(f"DocumentParser initialized with strategy: {chunk_strategy}, chunk_size: {chunk_size}")

    def parse(self, file_path: str) -> List[Document]:
        """
        根据文件扩展名选择合适的加载器解析文档，并切分文本。
        支持本地路径和 HTTP/HTTPS URL。
        """
        ext = document_extension(file_path)
        # 检测是否为 URL(支持带或不带协议头)
        is_url = file_path.startswith(('http://', 'https://')) or \
                 (not os.path.exists(file_path) and 
                  ('clouddn.com' in file_path or 'aliyuncs.com' in file_path or '/' in file_path))
        temp_file = None

        try:
            target_path = file_path
            
            # 如果是 URL，先下载到临时文件
            if is_url:
                try:
                    # 如果没有协议头，添加 https://
                    download_url = file_path
                    if not download_url.startswith(('http://', 'https://')):
                        download_url = 'https://' + download_url
                    
                    with requests.get(download_url, stream=True, timeout=30) as response:
                        response.raise_for_status()
                        with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as temp_file:
                            target_path = temp_file.name
                            downloaded=0
                            for chunk in response.iter_content(chunk_size=8192):
                                downloaded+=len(chunk)
                                if downloaded>MAX_FILE_BYTES:raise DocumentLimit("download size limit")
                                temp_file.write(chunk)
                except DocumentLimit:raise
                except Exception:
                    raise EmptyDocument("document download failed") from None
            else:
                if not os.path.exists(file_path):
                    raise FileNotFoundError(f"File not found: {file_path}")

            
            check_size(target_path)
            if ext == '.pdf':
                documents = parse_pdf(target_path, os.getenv('PDFTOPPM_PATH'))
            elif ext == '.docx':
                documents = parse_docx(target_path)
            elif ext == '.csv':
                documents = parse_csv(target_path)
            elif ext == '.txt':
                loader = TextLoader(target_path, encoding='utf-8')
                documents = loader.load()
            elif ext == '.md':
                loader = TextLoader(target_path, encoding='utf-8')
                documents = loader.load()
            elif ext in ['.png', '.jpg', '.jpeg', '.gif', '.bmp', '.tiff', '.tif']:
                # 处理图片文件，使用OCR
                try:
                    logger.info(f"Processing image file: {target_path}")
                    
                    # 检查Tesseract是否可用
                    if not tesseract_available:
                        logger.warning("Tesseract OCR is not available. Image OCR functionality is disabled.")
                        raise EmptyDocument('OCR unavailable')
                    else:
                        image = Image.open(target_path)
                        if image.width*image.height>20_000_000:
                            image.close()
                            raise DocumentLimit("image pixel limit")

                        # 优化图片预处理
                        # 1. 转换为灰度图（提高OCR准确率）
                        if image.mode != 'L':
                            image = image.convert('L')

                        # 2. 调整图片大小（如果太大）
                        max_size = 2000
                        if max(image.size) > max_size:
                            ratio = max_size / max(image.size)
                            new_size = tuple(int(dim * ratio) for dim in image.size)
                            image = image.resize(new_size, Image.Resampling.LANCZOS)
                            logger.info(f"Resized image from {image.size} to {new_size}")

                        # 3. 尝试多种语言配置
                        ocr_text = ""
                        ocr_errors = []

                        # 尝试组合语言包
                        lang_configs = [
                            'chi_sim+eng',  # 简体中文+英文
                            'chi_sim',      # 仅简体中文
                            'eng',          # 仅英文
                            'chi_tra+eng',  # 繁体中文+英文
                        ]

                        for lang in lang_configs:
                            try:
                                logger.info(f"Trying OCR with language: {lang}")
                                text = pytesseract.image_to_string(
                                    image,
                                    lang=lang,
                                    timeout=20,
                                    config='--psm 3 --oem 3'  # 自动页面分割，LSTM OCR引擎
                                )

                                if text and text.strip():
                                    ocr_text = text.strip()
                                    logger.info(f"OCR successful with language {lang}, text length: {len(ocr_text)}")
                                    # 预览前100个字符
                                    preview = ocr_text[:100].replace('\n', ' ')
                                    # Do not emit document contents to logs.
                                    break
                                else:
                                    logger.warning(f"No text detected with language: {lang}")
                            except Exception as lang_error:
                                error_msg = f"Language {lang} failed: {str(lang_error)}"
                                ocr_errors.append(error_msg)
                                logger.warning(error_msg)

                        # 如果所有语言都失败，尝试默认语言
                        if not ocr_text:
                            try:
                                logger.info("Trying OCR with default settings")
                                ocr_text = pytesseract.image_to_string(image, timeout=20).strip()
                            except Exception as default_error:
                                logger.error(f"Default OCR failed: {default_error}")

                        # 最终检查
                        if not ocr_text or not ocr_text.strip():
                            raise EmptyDocument('OCR detected no text')
                        else:
                            logger.info(f"OCR completed successfully. Text length: {len(ocr_text)}")

                        # 创建文档对象
                        documents = [Document(
                            page_content=ocr_text,
                            metadata={
                                "source": target_path,
                                "page": 1,
                                "file_type": "image",
                                "ocr_errors": ocr_errors if ocr_errors else None
                            }
                        )]
                except (EmptyDocument, DocumentLimit):
                    raise
                except Exception:
                    logger.warning("Image OCR failed")
                    raise EmptyDocument('OCR failed') from None
            else:
                raise ValueError(f"Unsupported file type: {ext}")

            # 使用自适应切分器进行文档切分
            chunks=[]
            for document in usable_documents(documents):
                if document.metadata.get("structured_row"):
                    chunks.append(document)
                else:
                    chunks.extend(self.chunker.split_documents([document]))
            chunks=usable_documents(chunks)
            for i,chunk in enumerate(chunks):
                chunk.metadata["chunk_index"]=i
                chunk.metadata["total_chunks"]=len(chunks)
            return chunks

        finally:
            # 清理临时文件
            if temp_file and os.path.exists(temp_file.name):
                try:
                    os.unlink(temp_file.name)
                except Exception:
                    pass

