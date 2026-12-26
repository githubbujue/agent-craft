package com.demo.aiknowledge.service;

import com.demo.aiknowledge.mapper.ConversationMapper;
import com.demo.aiknowledge.mapper.KnowledgeDocMapper;
import com.demo.aiknowledge.service.impl.AiServiceImpl;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.http.MediaType;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.test.web.client.MockRestServiceServer;
import org.springframework.web.client.RestTemplate;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.mock;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.requestTo;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withSuccess;

class AiServiceSseMalformedRegressionTest {
    @Test
    void invalidJsonAfterValidEndCannotBecomeSuccessfulEof() {
        String url = "http://python.test/api";
        RestTemplate rest = new RestTemplate();
        MockRestServiceServer server = MockRestServiceServer.bindTo(rest).build();
        AiServiceImpl service = new AiServiceImpl(mock(KnowledgeDocMapper.class), mock(ConversationMapper.class),
                rest, mock(StringRedisTemplate.class), new ObjectMapper(), mock(UserService.class),
                mock(CacheService.class), () -> "synthetic-token");
        ReflectionTestUtils.setField(service, "aiServiceUrl", url);
        String malformed = "data: {\"type\":\"end\",\"content\":\"answer\"}\n\ndata: malformed\n\n";
        server.expect(requestTo(url + "/ask/stream")).andRespond(withSuccess(malformed, MediaType.TEXT_EVENT_STREAM));
        List<Map<String,Object>> events = new ArrayList<>();
        assertThrows(IllegalStateException.class, () -> service.askStream("synthetic", "", 1L, 2L, events::add));
        assertEquals(1, events.size());
        server.verify();
    }
}
