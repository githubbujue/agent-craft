package com.demo.aiknowledge.service.impl;


import com.demo.aiknowledge.dto.AiResponse;
import com.demo.aiknowledge.entity.Conversation;
import com.demo.aiknowledge.entity.KnowledgeDoc;
import com.demo.aiknowledge.entity.User;
import com.demo.aiknowledge.config.CacheConfig;
import com.demo.aiknowledge.mapper.ConversationMapper;
import com.demo.aiknowledge.mapper.KnowledgeDocMapper;
import com.demo.aiknowledge.service.AiService;
import com.demo.aiknowledge.service.CacheService;
import com.demo.aiknowledge.service.InternalApiHeaders;
import com.demo.aiknowledge.service.InternalTokenSource;
import com.demo.aiknowledge.service.UserService;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpMethod;
import org.springframework.http.ResponseEntity;
import org.springframework.scheduling.annotation.Async;
import org.springframework.stereotype.Service;
import org.springframework.web.client.RestTemplate;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.function.Consumer;

@Service
@Slf4j
@RequiredArgsConstructor
public class AiServiceImpl implements AiService {

    private final KnowledgeDocMapper knowledgeDocMapper;
    private final ConversationMapper conversationMapper;
    private final RestTemplate restTemplate;
    private final StringRedisTemplate redisTemplate;
    private final ObjectMapper objectMapper;
    private final UserService userService;
    private final CacheService cacheService;
    private final InternalTokenSource tokenSource;

    @Value("${ai.service.url}")
    private String aiServiceUrl;
    
    /**
     * 判断问题是否是一般性问题，不需要参考来源
     * @param question 用户问题
     * @return 是否是一般性问题
     */
    private boolean isGeneralQuestion(String question) {
        String lowerQuestion = question.toLowerCase();
        // 检查问题是否包含关于系统自身、身份、功能等关键词
        String[] generalKeywords = {
            "你是谁", "你是什么", "你的名字", "你是做什么的", 
            "你的功能", "你能做什么", "你的作用", "你是谁开发的",
            "你来自哪里", "你好", "hello", "hi", "你好吗",
            "how are you", "你叫什么", "你是什么东西", "你是机器人吗",
            "你是AI吗", "你是智能助手吗", "你能帮助我吗", "你的能力",
            "我是谁", "我叫什么", "我的名字", "我的身份"
        };
        
        for (String keyword : generalKeywords) {
            if (lowerQuestion.contains(keyword)) {
                return true;
            }
        }
        return false;
    }

    /**
     * 判断回答是否是错误响应
     * @param answer 回答内容
     * @return 是否是错误响应
     */
    private boolean isErrorResponse(String answer) {
        if (answer == null) {
            return true;
        }
        String[] errorKeywords = {
            "AI服务暂时不可用",
            "服务不可用",
            "系统错误",
            "无法连接",
            "网络错误",
            "暂时无法回答",
            "稍后再试"
        };
        for (String keyword : errorKeywords) {
            if (answer.contains(keyword)) {
                return true;
            }
        }
        return false;
    }

    /**
     * 获取友好的错误提示语
     * @param errorType 错误类型
     * @return 友好的错误提示
     */
    private String getFriendlyErrorMessage(String errorType) {
        String[] friendlyMessages = {
            "正在努力处理您的问题，请稍等片刻...",
            "系统正在维护中，很快就会恢复，请稍后再试",
            "服务暂时繁忙，请稍后重试",
            "我正在连接知识库，请耐心等待",
            "让我想想，马上为您解答"
        };
        int index = Math.abs(errorType.hashCode()) % friendlyMessages.length;
        return friendlyMessages[index];
    }

    @Override
    public void parseDocument(String filePath, Long docId) {
        throw new IllegalArgumentException("Scoped document actor required");
    }

    @Override
    @Async
    public void parseDocument(String filePath, Long docId, Long kbId, Long actorId, boolean isAdmin) {
        if (actorId == null || actorId <= 0 || kbId == null || kbId <= 0)
            throw new IllegalArgumentException("Scoped document actor required");
        KnowledgeDoc doc = knowledgeDocMapper.selectById(docId);
        if (doc == null || !java.util.Objects.equals(doc.getKbId(), kbId)
                || !java.util.Objects.equals(doc.getFilePath(), filePath)) return;
        // Claim PENDING once. Retries use a scoped conditional FAILED -> PENDING update.
        if (knowledgeDocMapper.update(null, new com.baomidou.mybatisplus.core.conditions.update.UpdateWrapper<KnowledgeDoc>()
                .eq("id", docId).eq("kb_id", kbId).eq("status", "PENDING")
                .set("status", "PROCESSING").set("error_message", null)) != 1) return;
        try {
            Map<String, Object> requestBody = new HashMap<>();
            requestBody.put("file_path", filePath);
            requestBody.put("doc_id", docId);
            requestBody.put("kb_id", kbId);
            requestBody.put("user_id", String.valueOf(actorId));
            requestBody.put("is_admin", isAdmin);
            HttpEntity<Map<String, Object>> entity = new HttpEntity<>(requestBody, InternalApiHeaders.json(tokenSource.token()));
            ResponseEntity<Map> response = restTemplate.postForEntity(aiServiceUrl + "/parse", entity, Map.class);
            Map body = response.getBody();
            if (!response.getStatusCode().is2xxSuccessful() || body == null || !"success".equals(body.get("status"))
                    || !(body.get("chunks_count") instanceof Number count) || count.intValue() <= 0)
                throw new IllegalStateException("Document processing did not complete");
            knowledgeDocMapper.update(null, new com.baomidou.mybatisplus.core.conditions.update.UpdateWrapper<KnowledgeDoc>()
                    .eq("id", docId).eq("kb_id", kbId).eq("status", "PROCESSING")
                    .set("status", "COMPLETED").set("error_message", null));
        } catch (Exception e) {
            log.warn("Document parsing failed id={} cause={}", docId, e.getClass().getSimpleName());
            knowledgeDocMapper.update(null, new com.baomidou.mybatisplus.core.conditions.update.UpdateWrapper<KnowledgeDoc>()
                    .eq("id", docId).eq("kb_id", kbId).eq("status", "PROCESSING")
                    .set("status", "FAILED").set("error_message", "Document processing failed"));
        }
    }

    @Override
    public AiResponse ask(String question, String context, Long userId, Long conversationId) {
        return ask(question, context, userId, conversationId, List.of(1L), null, false);
    }

    @Override
    public AiResponse ask(String question, String context, Long userId, Long conversationId,
                          List<Long> kbIds, String kbMode, boolean privateContext) {
        log.debug("User QA request received");
        AiResponse aiResponse = new AiResponse();

        // 生成缓存键（包含userId，避免不同用户共享缓存导致数据泄露）
        // Answers are context- and authorization-dependent. Do not reuse the legacy
        // question-only cache (including entries from before scope enforcement).
        try {
            // 2. 构建请求（使用 /ask 接口，它内部已使用 RouterAgent）
            Map<String, Object> requestBody = buildAiRequestBody(question, context, userId, conversationId, kbIds, kbMode, privateContext);

            // 使用原来的 /ask 接口（它内部已使用 RouterAgent）
            String url = aiServiceUrl + "/ask";
            log.info(">>> [AI Service] 正在调用 Python 服务: {}", url);
            log.debug("AI request prepared");

            // 4. 发起调用
            ResponseEntity<Map> response;
            try {
                HttpEntity<Map<String, Object>> entity = new HttpEntity<>(requestBody,
                        InternalApiHeaders.json(tokenSource.token()));
                response = restTemplate.postForEntity(url, entity, Map.class);
            } catch (Exception e) {
                // 捕获网络层面的异常（如 ConnectionRefused, Timeout, UnknownHost）
                log.warn("AI HTTP request failed cause={}", e.getClass().getSimpleName());
                // 返回友好的错误响应，不暴露技术细节
                aiResponse.setAnswer(getFriendlyErrorMessage("network"));
                aiResponse.setSources(null);
                // 不要缓存错误响应
                return aiResponse;
            }

            log.info("<<< [AI Service] 响应状态码: {}", response.getStatusCode());
            log.debug("AI response received");

            // 5. 处理响应
            if (response.getStatusCode().is2xxSuccessful() && response.getBody() != null) {
                Map<String, Object> body = response.getBody();

                // 检查 Python 服务是否返回了预期的 answer 字段
                if (!body.containsKey("answer")) {
                    log.error("AI response shape invalid");
                    // 返回友好的错误响应，不暴露技术细节
                    aiResponse.setAnswer(getFriendlyErrorMessage("format"));
                    aiResponse.setSources(null);
                    // 不要缓存错误响应
                    return aiResponse;
                }

                String answer = (String) body.get("answer");
                aiResponse.setAnswer(answer);

                // 获取任务类型
                if (body.containsKey("task_type")) {
                    String taskType = (String) body.get("task_type");
                    aiResponse.setTaskType(taskType);
                    log.info("Task type detected: {}", taskType);
                }

                // 检查是否有参考来源
                if (body.containsKey("sources")) {
                    List<Map<String, Object>> sources = (List<Map<String, Object>>) body.get("sources");
                    if (sources != null && !sources.isEmpty()) {
                        for (Map<String, Object> source : sources) {
                            if (!source.containsKey("doc") && source.containsKey("doc_name")) {
                                source.put("doc", source.get("doc_name"));
                            }
                        }
                        aiResponse.setSources(sources);
                    }
                }

                // 只缓存非错误响应

                return aiResponse;
            } else {
                // 处理非 2xx 状态码（如 404, 500）
                log.error("AI response HTTP status={}", response.getStatusCode());
                // 返回友好的错误响应，不暴露技术细节
                aiResponse.setAnswer(getFriendlyErrorMessage("status"));
                aiResponse.setSources(null);
                // 不要缓存错误响应
                return aiResponse;
            }

        } catch (RuntimeException e) {
            // 重新抛出我们上面包装过的运行时异常
            throw e;
        } catch (Exception e) {
            // 捕获其他未知异常
            log.error(">>> [AI Service] 发生未知异常", e);
            // 返回友好的错误响应，不暴露技术细节
            aiResponse.setAnswer(getFriendlyErrorMessage("unknown"));
            aiResponse.setSources(null);
            // 不要缓存错误响应
            return aiResponse;
        }
    }


    /**
     * 构建调用 Python 问答接口的请求体 —— 同步 ask() 与流式 askStream() 共用。
     *
     * <p>为什么抽出来: 参数（尤其 conversation_id / user_id / is_admin）必须两边一致。
     * 项目曾因跨服务参数断链导致"AI 失忆"（conversation_id 未透传）, 复制粘贴两份
     * 请求体迟早再次出现不一致, 故收敛为单一事实来源。
     */
    private Map<String, Object> buildAiRequestBody(String question, String context,
                                                   Long userId, Long conversationId, List<Long> kbIds, String kbMode, boolean privateContext) {
        Map<String, Object> requestBody = new HashMap<>();
        requestBody.put("kb_ids", kbIds);
        if (kbMode != null) requestBody.put("kb_mode", kbMode);
        requestBody.put("private_context", privateContext);
        requestBody.put("question", question);
        requestBody.put("context", context);
        // 透传会话ID，供 Python 侧读写 Redis 会话记忆
        if (conversationId != null) {
            requestBody.put("conversation_id", String.valueOf(conversationId));
        }
        // 透传用户ID，供 Python 侧执行留痕(agent_run.user_id)
        if (userId != null) {
            requestBody.put("user_id", String.valueOf(userId));
        }

        // 普通聊天入口始终是用户链路：数据库主键不是权限角色。
        // 管理员能力仅由受 ROLE_ADMIN 保护的管理端方法 buildAdminRequestBody 开启。
        if (userId != null) {
            User user = userService.getById(userId);
            if (user != null) {
                requestBody.put("username", user.getUsername());
            }
        }
        requestBody.put("is_admin", false);
        return requestBody;
    }

    @Override
    public void askStream(String question, String context, Long userId, Long conversationId,
                          Consumer<Map<String, Object>> onEvent) {
        askStream(question, context, userId, conversationId, List.of(1L), null, false, onEvent);
    }

    @Override
    public void askStream(String question, String context, Long userId, Long conversationId,
                          List<Long> kbIds, String kbMode, boolean privateContext, Consumer<Map<String, Object>> onEvent) {
        executeEventStream(buildAiRequestBody(question, context, userId, conversationId, kbIds, kbMode, privateContext),
                "[AI Stream]", onEvent);
    }

    /**
     * 构建管理端调用 Python 问答接口的请求体 —— 同步 askForAdmin() 与流式
     * askStreamForAdmin() 共用。
     *
     * <p>为什么抽出来：与用户端的 {@link #buildAiRequestBody} 同理，参数必须两边一致。
     * 此前两个方法各自拼请求体，结果流式版传了 user_id、同步版漏了 —— 管理端走同步链路时
     * {@code agent_run.user_id} 恒为 NULL，执行记录无法按用户筛选。
     * 这类"复制粘贴两份、改一份忘一份"的问题在本项目已出现过一次（conversation_id 断链），
     * 故同样收敛为单一事实来源。
     *
     * <p>刻意不传 conversation_id：管理端会话表(admin_conversation)与用户会话表
     * (conversation)主键各自独立，透传会共用 Python 侧 Redis 记忆键，造成两侧对话记忆串号。
     * 管理端上下文仍由调用方拼好随 context 传入。
     */
    private Map<String, Object> buildAdminRequestBody(String question, String context, Long adminId, List<Long> kbIds, String kbMode) {
        Map<String, Object> requestBody = new HashMap<>();
        requestBody.put("kb_ids", kbIds);
        if (kbMode != null) requestBody.put("kb_mode", kbMode);
        requestBody.put("private_context", false);
        requestBody.put("question", question);
        requestBody.put("context", context);
        requestBody.put("is_admin", true);
        requestBody.put("username", "admin_" + adminId);
        // 透传管理员ID，供 Python 侧执行留痕(agent_run.user_id)
        if (adminId != null) {
            requestBody.put("user_id", String.valueOf(adminId));
        }
        return requestBody;
    }

    @Override
    public void askStreamForAdmin(String question, String context, Long adminId,
                                  Consumer<Map<String, Object>> onEvent) {
        askStreamForAdmin(question, context, adminId, List.of(1L), null, onEvent);
    }

    @Override
    public void askStreamForAdmin(String question, String context, Long adminId, List<Long> kbIds, String kbMode,
                                  Consumer<Map<String, Object>> onEvent) {
        executeEventStream(buildAdminRequestBody(question, context, adminId, kbIds, kbMode),
                "[Admin AI Stream]", onEvent);
    }

    /**
     * 调用 Python /ask/stream 并逐事件回调 —— 用户端与管理端流式链路共用。
     *
     * <p>关键: 用 execute + ResponseExtractor 逐行读取, 读到一条事件立即回调。
     * 不能用 postForEntity —— 它会等整个响应体读完才返回, 拿不到"边读边转发"的能力,
     * 流式就退化成"等待完成后一次性返回"。
     */
    private void executeEventStream(Map<String, Object> requestBody, String tag,
                                    Consumer<Map<String, Object>> onEvent) {
        String url = aiServiceUrl + "/ask/stream";
        log.debug("{} streaming request to {}", tag, url);

        HttpEntity<Map<String, Object>> entity = new HttpEntity<>(requestBody,
                InternalApiHeaders.json(tokenSource.token()));

        restTemplate.execute(url, HttpMethod.POST,
                restTemplate.httpEntityCallback(entity, Map.class),
                response -> {
                    try (BufferedReader reader = new BufferedReader(
                            new InputStreamReader(response.getBody(), StandardCharsets.UTF_8))) {
                        String line;
                        while ((line = reader.readLine()) != null) {
                            // Python 侧输出格式为 SSE: "data: {json}", 其余行（空行/心跳）忽略
                            if (!line.startsWith("data:")) {
                                continue;
                            }
                            String payload = line.substring("data:".length()).trim();
                            if (payload.isEmpty()) {
                                continue;
                            }
                            try {
                                @SuppressWarnings("unchecked")
                                Map<String, Object> event = objectMapper.readValue(payload, Map.class);
                                onEvent.accept(event);
                            } catch (Exception parseEx) {
                                // Malformed upstream data invalidates the whole answer.
                                throw new IllegalStateException("Invalid upstream SSE event");
                            }
                        }
                    }
                    return null;
                });
    }

    @Override
    @Async
    public void generateTitle(Long conversationId, String question) {
        log.debug("Generating title");
        try {
            Map<String, Object> requestBody = new HashMap<>();
            requestBody.put("question", question);

            HttpEntity<Map<String, Object>> entity = new HttpEntity<>(requestBody,
                    InternalApiHeaders.json(tokenSource.token()));

            String url = aiServiceUrl + "/summary";
            ResponseEntity<Map> response = restTemplate.postForEntity(url, entity, Map.class);

            if (response.getStatusCode().is2xxSuccessful() && response.getBody() != null) {
                String title = (String) response.getBody().get("title");
                if (title != null && !title.isEmpty()) {
                    Conversation conversation = conversationMapper.selectById(conversationId);
                    if (conversation != null) {
                        conversation.setTitle(title);
                        conversationMapper.updateById(conversation);
                        log.debug("Conversation title updated id={}", conversationId);
                    }
                }
            }
        } catch (Exception e) {
            log.error("Generate title failed", e);
        }
    }

    @Override
    public void deleteDoc(Long docId) {
        throw new IllegalArgumentException("Scoped document actor required");
    }

    @Override
    public void deleteDoc(Long docId, Long kbId, Long actorId, boolean isAdmin) {
        if (actorId == null || actorId <= 0 || kbId == null || kbId <= 0)
            throw new IllegalArgumentException("Scoped document actor required");
        // Synchronous: Java must not delete the database row if vector deletion fails.
        Map<String, Object> requestBody = new HashMap<>();
        requestBody.put("doc_id", docId);
        requestBody.put("file_path", "");
        requestBody.put("kb_id", kbId);
        requestBody.put("user_id", String.valueOf(actorId));
        requestBody.put("is_admin", isAdmin);
        HttpEntity<Map<String, Object>> entity = new HttpEntity<>(requestBody, InternalApiHeaders.json(tokenSource.token()));
        ResponseEntity<Map> response = restTemplate.postForEntity(aiServiceUrl + "/delete", entity, Map.class);
        if (!response.getStatusCode().is2xxSuccessful()) {
            throw new IllegalStateException("Vector deletion failed");
        }
    }

    @Override
    public Map<String, Object> askForAdmin(String question, String context, Long adminId) {
        return askForAdmin(question, context, adminId, List.of(1L), null);
    }

    @Override
    public Map<String, Object> askForAdmin(String question, String context, Long adminId, List<Long> kbIds, String kbMode) {
        log.info("[Admin AI] Admin question: {}, adminId: {}", question, adminId);
        Map<String, Object> response = new HashMap<>();

        try {
            // 与流式链路共用同一份请求体（含 user_id 透传）—— 详见 buildAdminRequestBody 注释
            Map<String, Object> requestBody = buildAdminRequestBody(question, context, adminId, kbIds, kbMode);

            HttpEntity<Map<String, Object>> entity = new HttpEntity<>(requestBody,
                    InternalApiHeaders.json(tokenSource.token()));

            String url = aiServiceUrl + "/ask";
            log.info(">>> [Admin AI Service] Calling Python service: {}", url);

            ResponseEntity<Map> httpResponse = restTemplate.postForEntity(url, entity, Map.class);

            if (httpResponse.getStatusCode().is2xxSuccessful() && httpResponse.getBody() != null) {
                Map<String, Object> body = httpResponse.getBody();
                response.put("answer", body.getOrDefault("answer", "抱歉，服务暂时不可用。"));
                response.put("task_type", body.getOrDefault("task_type", "admin_copilot"));
                response.put("sources", body.getOrDefault("sources", null));
                log.info("[Admin AI] Response received, task_type: {}", response.get("task_type"));
            } else {
                response.put("answer", "抱歉，服务暂时不可用，请稍后再试。");
                response.put("task_type", "admin_copilot");
                response.put("sources", null);
            }
        } catch (Exception e) {
            log.error("[Admin AI] Failed to call admin agent", e);
            response.put("answer", "抱歉，服务暂时不可用，请稍后再试。");
            response.put("task_type", "admin_copilot");
            response.put("sources", null);
        }

        return response;
    }
}