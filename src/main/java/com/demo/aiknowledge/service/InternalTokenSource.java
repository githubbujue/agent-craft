package com.demo.aiknowledge.service;

/**
 * 服务间内部调用 token 的来源（Java -> Python 的私有 HTTP 接口）。
 *
 * <p>抽成接口只为一件事：让 {@link SummaryGenerator} / {@link EmbeddingClient}
 * 的测试能传一个 lambda，而不是为了一个字符串去搭临时密钥目录。
 *
 * <p>约定：<b>永不返回 null</b>，取不到时返回空串，由调用方降级。
 */
public interface InternalTokenSource {

    /**
     * @return 当前可用的 token；取不到返回空串
     */
    String token();
}
