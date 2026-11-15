package com.demo.aiknowledge.service;

import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestTemplate;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Optional;

/**
 * 调用 Python 侧 /api/internal/embed 生成文本向量。
 *
 * <p>存在的理由：embedding 模型在 Python 侧（DashScope text-embedding-v1），
 * Java 侧若自己接一套 HTTP client 就会有第二份模型配置、第二套重试与超时，
 * 与"摘要生成器只有一个"同一个理由。
 *
 * <p>失败语义：<b>一律返回 Optional.empty()，绝不抛异常</b>。调用方（摘要落库 /
 * 向量召回）都必须在拿不到向量时降级，而不是写脏数据或让问答链路失败。
 */
@Component
@Slf4j
public class EmbeddingClient {

    private final RestTemplate restTemplate;
    private final String embedUrl;
    private final String internalToken;
    private final boolean enabled;

    public EmbeddingClient(@Qualifier("summaryRestTemplate") RestTemplate restTemplate,
                           @Value("${ai.service.url}") String aiServiceUrl,
                           @Value("${internal.token:}") String internalToken,
                           @Value("${memory.recall.vector.enabled:true}") boolean enabled) {
        this.restTemplate = restTemplate;
        this.embedUrl = aiServiceUrl + "/internal/embed";
        this.internalToken = internalToken;
        this.enabled = enabled;
    }

    /**
     * 开关关闭或未配置内部 token 时不可用 —— 后者必须视为不可用而不是"试一下"，
     * 否则每次召回都多打一次注定 503 的请求。
     */
    public boolean isAvailable() {
        return enabled && internalToken != null && !internalToken.isBlank();
    }

    /**
     * 批量向量化。返回的列表与入参一一对应；条数不匹配视为失败。
     */
    public Optional<List<double[]>> embed(List<String> texts) {
        if (!isAvailable() || texts == null || texts.isEmpty()) {
            return Optional.empty();
        }
        try {
            HttpHeaders headers = new HttpHeaders();
            headers.setContentType(MediaType.APPLICATION_JSON);
            headers.set("X-Internal-Token", internalToken);
            HttpEntity<Map<String, Object>> entity =
                    new HttpEntity<>(Map.of("texts", texts), headers);

            ResponseEntity<Map> response = restTemplate.postForEntity(embedUrl, entity, Map.class);
            Optional<List<double[]>> vectors = parseVectors(response.getBody());
            if (vectors.isEmpty()) {
                log.warn("[Embedding] 向量接口返回空结果 - texts: {}", texts.size());
                return Optional.empty();
            }
            if (vectors.get().size() != texts.size()) {
                log.warn("[Embedding] 向量条数不匹配 - 期望: {}, 实际: {}",
                        texts.size(), vectors.get().size());
                return Optional.empty();
            }
            return vectors;
        } catch (Exception e) {
            log.warn("[Embedding] 向量化失败, 降级到关键词召回 - texts: {}, error: {}",
                    texts.size(), e.getMessage());
            return Optional.empty();
        }
    }

    public Optional<double[]> embedOne(String text) {
        if (text == null || text.isBlank()) {
            return Optional.empty();
        }
        return embed(List.of(text)).map(list -> list.get(0));
    }

    /**
     * 解析 {@code {"vectors": [[...]], "dim": n}}。静态包可见以便单测直接喂 body。
     */
    @SuppressWarnings("unchecked")
    static Optional<List<double[]>> parseVectors(Map<?, ?> body) {
        if (body == null) {
            return Optional.empty();
        }
        Object raw = body.get("vectors");
        if (!(raw instanceof List<?> list) || list.isEmpty()) {
            return Optional.empty();
        }
        List<double[]> vectors = new ArrayList<>(list.size());
        for (Object item : list) {
            if (!(item instanceof List<?> numbers) || numbers.isEmpty()) {
                return Optional.empty();
            }
            double[] vector = new double[numbers.size()];
            for (int i = 0; i < numbers.size(); i++) {
                Object number = numbers.get(i);
                if (!(number instanceof Number n)) {
                    return Optional.empty();
                }
                vector[i] = n.doubleValue();
            }
            vectors.add(vector);
        }
        return Optional.of(vectors);
    }
}
