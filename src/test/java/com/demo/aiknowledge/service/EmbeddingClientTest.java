package com.demo.aiknowledge.service;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.web.client.RestTemplate;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * 向量客户端的解析与开关语义。
 *
 * <p>重点是不让"接口返回了但格式不对"变成 NPE —— 调用方只认 Optional.empty()。
 */
class EmbeddingClientTest {

    private static EmbeddingClient client(boolean enabled, String token) {
        return new EmbeddingClient(new RestTemplate(), "http://127.0.0.1:8000/api", () -> token, enabled);
    }

    private static Map<String, Object> body(Object vectors) {
        Map<String, Object> body = new HashMap<>();
        body.put("vectors", vectors);
        return body;
    }

    @Test
    @DisplayName("开关关闭或未配置 token 时视为不可用")
    void availabilityFollowsSwitchAndToken() {
        assertFalse(client(false, "token").isAvailable(), "开关关闭应不可用");
        assertFalse(client(true, "").isAvailable(), "未配置 token 应不可用");
        assertFalse(client(true, "   ").isAvailable(), "空白 token 应不可用");
        assertTrue(client(true, "token").isAvailable());
    }

    @Test
    @DisplayName("不可用时不发请求，直接返回 empty")
    void unavailableShortCircuits() {
        assertTrue(client(false, "token").embed(List.of("文本")).isEmpty());
        assertTrue(client(true, "").embed(List.of("文本")).isEmpty());
        assertTrue(client(true, "token").embed(List.of()).isEmpty());
    }

    @Test
    @DisplayName("正常解析向量数组")
    void parsesVectors() {
        List<Object> vectors = new ArrayList<>();
        vectors.add(List.of(0.1, 0.2));
        vectors.add(List.of(0.3, 0.4));

        Optional<List<double[]>> parsed = EmbeddingClient.parseVectors(body(vectors));

        assertTrue(parsed.isPresent());
        assertArrayEquals(new double[]{0.1, 0.2}, parsed.get().get(0), 1e-9);
        assertArrayEquals(new double[]{0.3, 0.4}, parsed.get().get(1), 1e-9);
    }

    @Test
    @DisplayName("body 缺 vectors / 空数组 / 元素非数组 / 元素含非数字 → empty")
    void rejectsMalformedBody() {
        assertTrue(EmbeddingClient.parseVectors(null).isEmpty());
        assertTrue(EmbeddingClient.parseVectors(new HashMap<>()).isEmpty());
        assertTrue(EmbeddingClient.parseVectors(body(new ArrayList<>())).isEmpty());
        assertTrue(EmbeddingClient.parseVectors(body(List.of("not-a-list"))).isEmpty());
        assertTrue(EmbeddingClient.parseVectors(body(List.of(List.of("x")))).isEmpty());
    }

    @Test
    @DisplayName("单条文本的解析结果与批量一致")
    void singleTextParsesLikeBatch() {
        List<Object> vectors = new ArrayList<>();
        vectors.add(List.of(0.5, 0.5));

        Optional<List<double[]>> parsed = EmbeddingClient.parseVectors(body(vectors));

        assertTrue(parsed.isPresent());
        assertEquals(1, parsed.get().size());
        assertArrayEquals(new double[]{0.5, 0.5}, parsed.get().get(0), 1e-9);
    }
}
