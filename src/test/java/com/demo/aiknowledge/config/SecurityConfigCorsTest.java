package com.demo.aiknowledge.config;

import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;
import org.springframework.web.cors.CorsConfigurationSource;
import org.springframework.web.cors.DefaultCorsProcessor;

import static org.junit.jupiter.api.Assertions.*;

class SecurityConfigCorsTest {
    private final CorsConfigurationSource source = new SecurityConfig(null).corsConfigurationSource();
    private final DefaultCorsProcessor processor = new DefaultCorsProcessor();

    private MockHttpServletResponse cors(String origin, String method, String path) throws Exception {
        MockHttpServletRequest request = new MockHttpServletRequest(method, path);
        request.setScheme("http");
        request.setServerName("localhost");
        request.setServerPort(8080);
        request.addHeader("Origin", origin);
        if ("OPTIONS".equals(method)) {
            request.addHeader("Access-Control-Request-Method", "POST");
            request.addHeader("Access-Control-Request-Headers", "authorization,content-type");
        }
        MockHttpServletResponse response = new MockHttpServletResponse();
        boolean allowed = processor.processRequest(source.getCorsConfiguration(request), request, response);
        if (allowed) {
            assertNotEquals(403, response.getStatus());
        } else {
            assertEquals(403, response.getStatus());
        }
        return response;
    }

    @Test
    void acceptsBothExactLoopbackFrontendOriginsForAdminAndOrdinaryLogin() throws Exception {
        for (String origin : new String[]{"http://localhost:3000", "http://127.0.0.1:3000"}) {
            for (String api : new String[]{"/api/admin/login", "/api/auth/login", "/api/chat/stream"}) {
                MockHttpServletResponse actual = cors(origin, "POST", api);
                assertEquals(200, actual.getStatus());
                assertEquals(origin, actual.getHeader("Access-Control-Allow-Origin"));
                assertEquals("true", actual.getHeader("Access-Control-Allow-Credentials"));
                MockHttpServletResponse preflight = cors(origin, "OPTIONS", api);
                assertEquals(200, preflight.getStatus());
                assertEquals(origin, preflight.getHeader("Access-Control-Allow-Origin"));
            }
        }
    }

    @Test
    void rejectsUntrustedOriginsIncludingLookalikeAndDifferentPort() throws Exception {
        for (String origin : new String[]{"https://example.invalid", "http://127.0.0.1:3001", "http://localhost.example.invalid:3000", "null"}) {
            MockHttpServletResponse response = cors(origin, "POST", "/api/admin/login");
            assertEquals(403, response.getStatus());
            assertNull(response.getHeader("Access-Control-Allow-Origin"));
        }
    }
}
