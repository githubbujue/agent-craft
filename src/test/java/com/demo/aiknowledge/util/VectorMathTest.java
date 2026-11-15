package com.demo.aiknowledge.util;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * 向量工具的行为约束。
 *
 * <p>这些用例存在的意义：召回链路上任何一条脏数据（半截 JSON、维度不一致、
 * 全零向量）都不允许抛异常 —— 一抛就是把整个问答链路带下水。
 */
class VectorMathTest {

    @Test
    @DisplayName("同向向量相似度为 1")
    void sameDirection() {
        assertEquals(1.0, VectorMath.cosine(new double[]{1, 2, 3}, new double[]{2, 4, 6}), 1e-9);
    }

    @Test
    @DisplayName("正交向量相似度为 0")
    void orthogonal() {
        assertEquals(0.0, VectorMath.cosine(new double[]{1, 0}, new double[]{0, 1}), 1e-9);
    }

    @Test
    @DisplayName("反向向量相似度为 -1")
    void opposite() {
        assertEquals(-1.0, VectorMath.cosine(new double[]{1, 1}, new double[]{-1, -1}), 1e-9);
    }

    @Test
    @DisplayName("维度不一致或含 null 时返回 0，而不是抛异常")
    void illegalInputsReturnZero() {
        assertEquals(0.0, VectorMath.cosine(new double[]{1, 2}, new double[]{1, 2, 3}), 1e-9);
        assertEquals(0.0, VectorMath.cosine(null, new double[]{1}), 1e-9);
        assertEquals(0.0, VectorMath.cosine(new double[0], new double[0]), 1e-9);
        assertEquals(0.0, VectorMath.cosine(new double[]{0, 0}, new double[]{1, 1}), 1e-9);
    }

    @Test
    @DisplayName("JSON 往返不丢精度到 1e-6 以内")
    void jsonRoundTrip() {
        double[] vector = {0.123456, -0.987654, 0.0, 1.0};
        double[] parsed = VectorMath.fromJson(VectorMath.toJson(vector));

        assertArrayEquals(vector, parsed, 1e-6);
    }

    @Test
    @DisplayName("空向量序列化为 null")
    void emptyVectorSerializesToNull() {
        assertNull(VectorMath.toJson(null));
        assertNull(VectorMath.toJson(new double[0]));
    }

    @Test
    @DisplayName("非法 JSON 解析为 null")
    void illegalJsonReturnsNull() {
        assertNull(VectorMath.fromJson(null));
        assertNull(VectorMath.fromJson(""));
        assertNull(VectorMath.fromJson("not-a-vector"));
        assertNull(VectorMath.fromJson("[]"));
        assertNull(VectorMath.fromJson("[1,abc]"));
        assertNull(VectorMath.fromJson("[1,2"));
    }

    @Test
    @DisplayName("落库体积：1024 维序列化后不超过 12KB")
    void serializedSizeIsBounded() {
        double[] vector = new double[1024];
        for (int i = 0; i < vector.length; i++) {
            vector[i] = Math.sin(i) / 3;
        }

        String json = VectorMath.toJson(vector);

        // 完整 double 序列化约 20KB；保 6 位小数后应明显更小
        assertTrue(json.length() < 12 * 1024, "序列化长度 " + json.length() + " 超出预期");
    }
}
