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
import static org.mockito.Mockito.*;
import static org.mockito.ArgumentMatchers.*;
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
        KnowledgeDocMapper docs = mock(KnowledgeDocMapper.class);
        com.demo.aiknowledge.entity.KnowledgeDoc doc = new com.demo.aiknowledge.entity.KnowledgeDoc();
        doc.setId(1L); doc.setKbId(1L); doc.setFilePath("synthetic.txt");
        when(docs.selectById(1L)).thenReturn(doc);
        when(docs.update(isNull(), any(com.baomidou.mybatisplus.core.conditions.Wrapper.class))).thenReturn(1);
        service = new AiServiceImpl(docs, mock(ConversationMapper.class),
                rest, mock(StringRedisTemplate.class), new ObjectMapper(), mock(UserService.class),
                mock(CacheService.class), token::get);
        ReflectionTestUtils.setField(service, "aiServiceUrl", URL);
    }

    @Test
    void everyPrivateBusinessCallUsesSharedToken() {
        server.expect(requestTo(URL + "/parse")).andExpect(header(InternalApiHeaders.TOKEN_HEADER, TOKEN))
                .andExpect(jsonPath("$.kb_id").value(1)).andExpect(jsonPath("$.user_id").value("1"))
                .andRespond(withSuccess("{\"status\":\"success\",\"chunks_count\":1}", MediaType.APPLICATION_JSON));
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

        service.parseDocument("synthetic.txt", 1L, 1L, 1L, true);
        // Normal user id 1 is NOT an administrator.
        assertEquals("test", service.ask("test", "", 1L, 9L).getAnswer());
        List<Map<String, Object>> events = new ArrayList<>();
        service.askStream("test", "", 1L, 9L, events::add);
        service.generateTitle(9L, "test");
        service.deleteDoc(1L, 1L, 1L, true);
        assertEquals("test", service.askForAdmin("test", "", 1L).get("answer"));
        service.askStreamForAdmin("test", "", 1L, events::add);
        assertEquals(List.of("token", "end", "token", "end"),
                events.stream().map(event -> event.get("type")).toList());
        server.verify();
    }

    @Test
    void bridgeIncludesAuthorizedScopeAndDoesNotReuseLegacyAnswerCache() {
        server.expect(requestTo(URL + "/ask"))
                .andExpect(jsonPath("$.kb_ids[0]").value(1))
                .andExpect(jsonPath("$.kb_ids[1]").value(7))
                .andExpect(jsonPath("$.kb_mode").value("auto"))
                .andExpect(jsonPath("$.private_context").value(true))
                .andExpect(jsonPath("$.is_admin").value(false))
                .andRespond(withSuccess("{\"answer\":\"scoped\",\"sources\":[{\"kb_id\":7,\"kb_name\":\"Personal\",\"doc_id\":23}]}", MediaType.APPLICATION_JSON));
        server.expect(requestTo(URL + "/ask"))
                .andExpect(jsonPath("$.kb_ids[0]").value(1))
                .andExpect(jsonPath("$.kb_mode").value("manual"))
                .andExpect(jsonPath("$.private_context").value(true))
                .andRespond(withSuccess("{\"answer\":\"shared-only\"}", MediaType.APPLICATION_JSON));
        assertEquals("7", String.valueOf(service.ask("same", "", 42L, 9L,
                List.of(1L,7L), "auto", true).getSources().get(0).get("kb_id")));
        assertEquals("shared-only", service.ask("same", "", 42L, 9L,
                List.of(1L), "manual", true).getAnswer());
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
