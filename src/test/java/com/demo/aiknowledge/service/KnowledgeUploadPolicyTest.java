package com.demo.aiknowledge.service;

import com.demo.aiknowledge.exception.GlobalExceptionHandler;
import com.demo.aiknowledge.exception.KnowledgeUploadException;
import com.demo.aiknowledge.mapper.DocViewLogMapper;
import com.demo.aiknowledge.mapper.KnowledgeDocMapper;
import com.demo.aiknowledge.service.impl.KnowledgeServiceImpl;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.http.HttpStatus;
import org.springframework.mock.web.MockMultipartFile;
import org.springframework.web.multipart.MaxUploadSizeExceededException;
import org.springframework.web.multipart.MultipartException;
import org.springframework.web.multipart.support.MissingServletRequestPartException;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class KnowledgeUploadPolicyTest {
    @ParameterizedTest
    @ValueSource(strings={"a.TXT","a.Md","a.pdf","a.docx","a.png","a.JPG","a.jpeg","a.gif","a.bmp","a.tiff","a.tif","a.csv","a.CSV"})
    void permittedNames(String name) {
        assertEquals(name, KnowledgeUploadPolicy.validate(new MockMultipartFile("file", name, null, new byte[]{1})));
    }

    @ParameterizedTest
    @ValueSource(strings={"a.doc","a.exe","a.zip","a.xlsx","a.pptx","without_extension",".txt"})
    void unsupportedNeverReachesStorage(String name) {
        assertRejected(name, new byte[]{1}, HttpStatus.UNSUPPORTED_MEDIA_TYPE);
    }

    @ParameterizedTest
    @ValueSource(strings={""," ","../a.txt","..\\a.txt","C:\\a.txt","a?.txt","a#.txt","a.txt ","a%2f.txt"})
    void unsafeNamesNeverReachStorage(String name) {
        assertRejected(name, new byte[]{1}, HttpStatus.BAD_REQUEST);
    }

    @ParameterizedTest
    @ValueSource(strings={"text/csv", "text/plain", "application/vnd.ms-excel", "application/octet-stream"})
    void validUtf8CsvAcceptsBrowserMimeVariants(String mime) {
        byte[] csv = ("\uFEFF编号,备注\r\n" + "SYN-001,\"示例,数据\"\r\n")
                .getBytes(java.nio.charset.StandardCharsets.UTF_8);
        assertEquals("样例.CSV", KnowledgeUploadPolicy.validate(
                new MockMultipartFile("file", "样例.CSV", mime, csv)));
    }

    @Test
    void csvMimeDoesNotPermitUnsupportedExtension() {
        assertEquals(HttpStatus.UNSUPPORTED_MEDIA_TYPE,
                assertThrows(KnowledgeUploadException.class,
                        () -> KnowledgeUploadPolicy.validate(new MockMultipartFile(
                                "file", "synthetic.xlsx", "text/csv", new byte[]{1}))).getStatus());
    }

    @Test
    void csvEmptyAndUnsafeNamesNeverReachStorage() {
        assertRejected("empty.csv", new byte[0], HttpStatus.BAD_REQUEST);
        assertRejected("../synthetic.csv", new byte[]{1}, HttpStatus.BAD_REQUEST);
    }

    @Test
    void emptyNeverReachesStorage() {
        assertRejected("a.txt", new byte[0], HttpStatus.BAD_REQUEST);
    }

    private void assertRejected(String name, byte[] body, HttpStatus expected) {
        KnowledgeDocMapper mapper = mock(KnowledgeDocMapper.class);
        DocViewLogMapper logMapper = mock(DocViewLogMapper.class);
        AiService ai = mock(AiService.class);
        KnowledgeService service = new KnowledgeServiceImpl(mapper, logMapper, ai, mock(KnowledgeBaseService.class));
        assertEquals(expected, assertThrows(KnowledgeUploadException.class,
                () -> service.saveDoc(new MockMultipartFile("file", name, null, body), null)).getStatus());
        verifyNoInteractions(mapper, logMapper, ai);
    }

    @Test
    void mappedStatusCodes() throws Exception {
        GlobalExceptionHandler handler = new GlobalExceptionHandler();
        assertEquals(HttpStatus.UNSUPPORTED_MEDIA_TYPE, handler.handleKnowledgeUpload(
                new KnowledgeUploadException(HttpStatus.UNSUPPORTED_MEDIA_TYPE,"unsupported")).getStatusCode());
        assertEquals(413, handler.handleMultipartLimit(new MaxUploadSizeExceededException(1024)).getCode());
        assertEquals(400, handler.handleInvalidMultipart(new MissingServletRequestPartException("file")).getCode());
        assertEquals(400, handler.handleInvalidMultipart(new MultipartException("synthetic")).getCode());
    }
}
