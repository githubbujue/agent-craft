package com.demo.aiknowledge.service;

import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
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
    private final InternalTokenSource tokenSource;
    private final boolean enabled;

    /** 首次失败时打一条 error：warn 会被淹没，配置问题必须显眼一次 */
    private volatile boolean failureReported = false;

    public EmbeddingClient(@Qualifier("summaryRestTemplate") RestTemplate restTemplate,
                           @Value("${ai.service.url}") String aiServiceUrl,
                           InternalTokenSource tokenSource,
                           @Value("${memory.recall.vector.enabled:true}") boolean enabled) {
        this.restTemplate = restTemplate;
        this.embedUrl = aiServiceUrl + "/internal/embed";
        this.tokenSource = tokenSource;
        this.enabled = enabled;

        // 启动自检：缺 token 时不要等到"召回没命中"才发现配置没生效
        if (enabled && !isAvailable()) {
            log.error("[Embedding] 内部向量接口不可用（enabled={}，token={}）—— 跨会话召回将降级为 2-gram。"
                            + "请确认 .secrets/internal-token 可读写，或两侧显式配置同一个 INTERNAL_TOKEN",
                    enabled, tokenSource.token().isBlank() ? "不可用" : "已配置");
        }
    }

    /**
     * 开关关闭或取不到内部 token 时不可用 —— 后者必须视为不可用而不是"试一下"，
     * 否则每次召回都多打一次注定 503 的请求。
     */
    public boolean isAvailable() {
        return enabled && !tokenSource.token().isBlank();
    }

    /**
     * 批量向量化。返回的列表与入参一一对应；条数不匹配视为失败。
     */
    public Optional<List<double[]>> embed(List<String> texts) {
        if (!enabled || texts == null || texts.isEmpty()) {
            return Optional.empty();
        }
        String internalToken = tokenSource.token();
        if (internalToken.isBlank()) {
            return Optional.empty();
        }
        try {
            HttpHeaders headers = InternalApiHeaders.json(internalToken);
            HttpEntity<Map<String, Object>> entity =
                    new HttpEntity<>(Map.of("texts", texts), headers);

            ResponseEntity<Map> response = restTemplate.postForEntity(embedUrl, entity, Map.class);
            Optional<List<double[]>> vectors = parseVectors(response.getBody());
            if (vectors.isEmpty()) {
                log.warn("[Embedding] 向量接口返回空结果 - texts: {}", texts.size());
                reportFailure(new IllegalStateException("向量接口返回空结果"));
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
            reportFailure(e);
            return Optional.empty();
        }
    }

    /**
     * 首次失败时打一条 error 并带上排查方向。
     *
     * <p>为什么不能只有 warn：内部接口失败的两种常见原因（token 两边不一致、Python 未就绪）
     * 都表现为"召回命中率变低"，没有任何报错指向配置 —— warn 级日志根本不会被看到。
     */
    private void reportFailure(Exception e) {
        if (failureReported) {
            return;
        }
        failureReported = true;
        log.error("[Embedding] 内部向量接口调用失败，跨会话召回已降级为 2-gram。"
                        + "排查方向：① INTERNAL_TOKEN 是否与 Python 侧一致（共用的密钥文件，或两侧一致的显式环境变量）；"
                        + "② Python 服务是否已就绪；③ 模型额度是否用尽。error: {}",
                e.getMessage());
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
