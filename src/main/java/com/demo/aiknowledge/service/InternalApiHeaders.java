package com.demo.aiknowledge.service;

import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;

/** Explicit headers for private Python HTTP calls; does not buffer SSE responses. */
public final class InternalApiHeaders {
    public static final String TOKEN_HEADER = "X-Internal-Token";

    private InternalApiHeaders() {
    }

    public static HttpHeaders json(String token) {
        if (token == null || token.isBlank()) {
            throw new IllegalStateException("AI internal authentication is unavailable");
        }
        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.APPLICATION_JSON);
        headers.set(TOKEN_HEADER, token);
        return headers;
    }
}
