package com.demo.aiknowledge.util;

import java.util.Locale;

/**
 * 向量工具：JSON 编解码 + 余弦相似度。
 *
 * <p>设计约束：
 * <ul>
 *   <li>只做纯计算，不抛异常 —— 任何解析失败返回 null、任何非法维度返回 0，
 *       调用方据此降级到关键词召回，而不是让召回链路因为一条脏数据整体失败</li>
 *   <li>落库格式保留 6 位小数：`text` 列存 JSON，1024 维按完整 double 输出单行就 20KB，
 *       6 位小数后约 9KB；对相似度排序没有可观测影响</li>
 * </ul>
 */
public final class VectorMath {

    private static final String NUMBER_FORMAT = "%.6f";

    private VectorMath() {
    }

    /**
     * 余弦相似度。维度不一致、空向量、零向量一律返回 0（视为不相关），不抛异常。
     */
    public static double cosine(double[] a, double[] b) {
        if (a == null || b == null || a.length == 0 || a.length != b.length) {
            return 0.0;
        }
        double dot = 0.0;
        double normA = 0.0;
        double normB = 0.0;
        for (int i = 0; i < a.length; i++) {
            dot += a[i] * b[i];
            normA += a[i] * a[i];
            normB += b[i] * b[i];
        }
        if (normA == 0.0 || normB == 0.0) {
            return 0.0;
        }
        return dot / (Math.sqrt(normA) * Math.sqrt(normB));
    }

    public static String toJson(double[] vector) {
        if (vector == null || vector.length == 0) {
            return null;
        }
        StringBuilder sb = new StringBuilder(vector.length * 10 + 2).append('[');
        for (int i = 0; i < vector.length; i++) {
            if (i > 0) {
                sb.append(',');
            }
            sb.append(String.format(Locale.ROOT, NUMBER_FORMAT, vector[i]));
        }
        return sb.append(']').toString();
    }

    /**
     * 解析 {@link #toJson} 产出的字符串。任何异常（空、非数组、非数字）返回 null。
     */
    public static double[] fromJson(String json) {
        if (json == null) {
            return null;
        }
        String body = json.trim();
        if (body.length() < 2 || body.charAt(0) != '[' || body.charAt(body.length() - 1) != ']') {
            return null;
        }
        body = body.substring(1, body.length() - 1).trim();
        if (body.isEmpty()) {
            return null;
        }
        String[] parts = body.split(",");
        double[] vector = new double[parts.length];
        try {
            for (int i = 0; i < parts.length; i++) {
                vector[i] = Double.parseDouble(parts[i].trim());
            }
        } catch (NumberFormatException e) {
            return null;
        }
        return vector;
    }
}
