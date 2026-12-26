package com.demo.aiknowledge.exception;

import org.springframework.http.HttpStatus;

public final class KnowledgeUploadException extends RuntimeException {
    private final HttpStatus status;

    public KnowledgeUploadException(HttpStatus status, String message) {
        super(message);
        this.status = status;
    }

    public HttpStatus getStatus() {
        return status;
    }
}
