package com.demo.aiknowledge.service;

import com.demo.aiknowledge.exception.KnowledgeUploadException;
import org.springframework.http.HttpStatus;
import org.springframework.web.multipart.MultipartFile;

import java.util.Locale;
import java.util.Set;

public final class KnowledgeUploadPolicy {
    private static final Set<String> EXTENSIONS = Set.of("txt", "md", "pdf", "docx", "csv",
            "png", "jpg", "jpeg", "gif", "bmp", "tiff", "tif");

    private KnowledgeUploadPolicy() {}

    public static String validate(MultipartFile file) {
        if (file == null || file.isEmpty()) {
            throw new KnowledgeUploadException(HttpStatus.BAD_REQUEST, "请选择非空文件");
        }
        String filename = file.getOriginalFilename();
        if (filename == null || filename.isBlank() || !filename.equals(filename.strip())
                || filename.endsWith(".") || filename.chars().anyMatch(c -> Character.isISOControl(c)
                    || "/\\:<>\"|?*#%".indexOf(c) >= 0)) {
            throw new KnowledgeUploadException(HttpStatus.BAD_REQUEST, "文件名无效");
        }
        int dot = filename.lastIndexOf('.');
        if (dot <= 0 || !EXTENSIONS.contains(filename.substring(dot + 1).toLowerCase(Locale.ROOT))) {
            throw new KnowledgeUploadException(HttpStatus.UNSUPPORTED_MEDIA_TYPE, "不支持的文档格式");
        }
        return filename;
    }
}
