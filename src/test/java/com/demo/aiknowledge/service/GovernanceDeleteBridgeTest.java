package com.demo.aiknowledge.service;
import org.junit.jupiter.api.Test;
import org.springframework.http.MediaType;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.test.web.client.MockRestServiceServer;
import org.springframework.web.client.RestTemplate;
import static org.junit.jupiter.api.Assertions.*;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.*;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withSuccess;
class GovernanceDeleteBridgeTest {
    @Test void exactInternalTokenAndScope() {
        RestTemplate rest=new RestTemplate();var server=MockRestServiceServer.bindTo(rest).build();
        GovernanceDeleteBridge bridge=new GovernanceDeleteBridge(rest,()->"synthetic-test-token");
        ReflectionTestUtils.setField(bridge,"aiServiceUrl","http://python.test/api");
        server.expect(requestTo("http://python.test/api/governance/delete"))
                .andExpect(header("X-Internal-Token","synthetic-test-token"))
                .andExpect(jsonPath("$.admin_id").value(42)).andExpect(jsonPath("$.doc_id").value(81))
                .andExpect(jsonPath("$.kb_id").value(7)).andExpect(jsonPath("$.request_id").value("synthetic-request"))
                .andRespond(withSuccess("{\"status\":\"success\"}",MediaType.APPLICATION_JSON));
        assertDoesNotThrow(()->bridge.delete(42,81,7,"synthetic-request"));server.verify();
    }
}
