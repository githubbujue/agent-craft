package com.demo.aiknowledge.service;

import com.demo.aiknowledge.mapper.ConversationMapper;
import com.demo.aiknowledge.mapper.KnowledgeDocMapper;
import com.demo.aiknowledge.service.impl.AiServiceImpl;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.http.MediaType;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.test.web.client.MockRestServiceServer;
import org.springframework.web.client.RestTemplate;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicReference;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.mock;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.*;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withSuccess;

class AiServiceInternalAuthTest {
    private static final String URL = "http://python.test/api";
    private static final String TOKEN = "synthetic-service-token";
    private static final String SSE = "data: {\"type\":\"token\",\"content\":\"test\"}\n\n"
            + "data: {\"type\":\"end\",\"content\":\"test\"}\n\n";
    private final AtomicReference<String> token = new AtomicReference<>(TOKEN);
    private MockRestServiceServer server;
    private AiServiceImpl service;

    @BeforeEach
    void setup() {
        RestTemplate rest = new RestTemplate();
        server = MockRestServiceServer.bindTo(rest).build();
        service = new AiServiceImpl(mock(KnowledgeDocMapper.class), mock(ConversationMapper.class),
                rest, mock(StringRedisTemplate.class), new ObjectMapper(), mock(UserService.class),
                mock(CacheService.class), token::get);
        ReflectionTestUtils.setField(service, "aiServiceUrl", URL);
    }

    @Test
    void everyPrivateBusinessCallUsesSharedToken() {
        server.expect(requestTo(URL + "/parse")).andExpect(header(InternalApiHeaders.TOKEN_HEADER, TOKEN))
                .andRespond(withSuccess("{}", MediaType.APPLICATION_JSON));
        server.expect(requestTo(URL + "/ask")).andExpect(header(InternalApiHeaders.TOKEN_HEADER, TOKEN))
                .andExpect(jsonPath("$.is_admin").value(false))
                .andRespond(withSuccess("{\"answer\":\"test\"}", MediaType.APPLICATION_JSON));
        server.expect(requestTo(URL + "/ask/stream")).andExpect(header(InternalApiHeaders.TOKEN_HEADER, TOKEN))
                .andExpect(jsonPath("$.is_admin").value(false))
                .andRespond(withSuccess(SSE, MediaType.TEXT_EVENT_STREAM));
        server.expect(requestTo(URL + "/summary")).andExpect(header(InternalApiHeaders.TOKEN_HEADER, TOKEN))
                .andRespond(withSuccess("{\"title\":\"test\"}", MediaType.APPLICATION_JSON));
        server.expect(requestTo(URL + "/delete")).andExpect(header(InternalApiHeaders.TOKEN_HEADER, TOKEN))
                .andRespond(withSuccess("{}", MediaType.APPLICATION_JSON));
        server.expect(requestTo(URL + "/ask")).andExpect(header(InternalApiHeaders.TOKEN_HEADER, TOKEN))
                .andExpect(jsonPath("$.is_admin").value(true))
                .andRespond(withSuccess("{\"answer\":\"test\"}", MediaType.APPLICATION_JSON));
        server.expect(requestTo(URL + "/ask/stream")).andExpect(header(InternalApiHeaders.TOKEN_HEADER, TOKEN))
                .andExpect(jsonPath("$.is_admin").value(true))
                .andRespond(withSuccess(SSE, MediaType.TEXT_EVENT_STREAM));

        service.parseDocument("synthetic.txt", 1L);
        // Normal user id 1 is NOT an administrator.
        assertEquals("test", service.ask("test", "", 1L, 9L).getAnswer());
        List<Map<String, Object>> events = new ArrayList<>();
        service.askStream("test", "", 1L, 9L, events::add);
        service.generateTitle(9L, "test");
        service.deleteDoc(1L);
        assertEquals("test", service.askForAdmin("test", "", 1L).get("answer"));
        service.askStreamForAdmin("test", "", 1L, events::add);
        assertEquals(List.of("token", "end", "token", "end"),
                events.stream().map(event -> event.get("type")).toList());
        server.verify();
    }

    @Test
    void nextRequestUsesRotatedToken() {
        server.expect(requestTo(URL + "/ask/stream")).andExpect(header(InternalApiHeaders.TOKEN_HEADER, TOKEN))
                .andRespond(withSuccess(SSE, MediaType.TEXT_EVENT_STREAM));
        server.expect(requestTo(URL + "/ask/stream")).andExpect(header(InternalApiHeaders.TOKEN_HEADER, "rotated"))
                .andRespond(withSuccess(SSE, MediaType.TEXT_EVENT_STREAM));
        service.askStream("test", "", 2L, 9L, event -> {});
        token.set("rotated");
        service.askStream("test", "", 2L, 9L, event -> {});
        server.verify();
    }

    @Test
    void missingTokenDoesNotSendRequest() {
        token.set("");
        assertThrows(IllegalStateException.class,
                () -> service.askStream("test", "", 2L, 9L, event -> {}));
        assertNotNull(service.ask("test", "", 2L, 9L).getAnswer());
        server.verify();
    }
}
