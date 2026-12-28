package com.demo.aiknowledge.service;

import lombok.RequiredArgsConstructor;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpEntity;
import org.springframework.http.ResponseEntity;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestTemplate;
import java.util.Map;

/** Deliberately separate from ordinary user/admin knowledge-scope APIs. */
@Component
@RequiredArgsConstructor
public class GovernanceDeleteBridge {
    private final RestTemplate restTemplate;
    private final InternalTokenSource tokenSource;
    @Value("${ai.service.url:http://localhost:8000/api}")
    private String aiServiceUrl;

    public void delete(long adminId,long docId,long kbId,String requestId) {
        var body = Map.of("admin_id", adminId,"doc_id", docId,"kb_id", kbId,"request_id",requestId);
        ResponseEntity<Map> response=restTemplate.postForEntity(aiServiceUrl+"/governance/delete",
                new HttpEntity<>(body,InternalApiHeaders.json(tokenSource.token())),Map.class);
        if(!response.getStatusCode().is2xxSuccessful()||response.getBody()==null
                ||!"success".equals(response.getBody().get("status")))
            throw new IllegalStateException("Governance vector deletion not confirmed");
    }
}
