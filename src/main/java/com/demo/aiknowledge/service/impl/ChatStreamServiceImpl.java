package com.demo.aiknowledge.service.impl;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.demo.aiknowledge.common.ErrorCode;
import com.demo.aiknowledge.entity.Conversation;
import com.demo.aiknowledge.entity.Message;
import com.demo.aiknowledge.exception.BusinessException;
import com.demo.aiknowledge.mapper.ConversationMapper;
import com.demo.aiknowledge.mapper.MessageMapper;
import com.demo.aiknowledge.service.AiService;
import com.demo.aiknowledge.service.ChatPersistenceService;
import com.demo.aiknowledge.service.ChatStreamService;
import com.demo.aiknowledge.service.ConversationContextService;
import com.demo.aiknowledge.service.ConversationLifecycle;
import com.demo.aiknowledge.service.QaUnansweredService;
import com.fasterxml.jackson.databind.ObjectMapper;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.core.task.TaskExecutor;
import org.springframework.stereotype.Service;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

import java.util.Map;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * 聊天流式回答服务实现
 *
 * <p>线程模型: 请求线程只做"校验 + tx1 落库 + 返回 emitter", 真正的转发在独立线程执行。
 * 原因: SSE 是长连接（一次回答可能十几秒）, 若在请求线程同步等待, Tomcat 线程会被占满,
 * 并发几个用户就会拒绝服务。
 */
@Service
@Slf4j
@RequiredArgsConstructor
public class ChatStreamServiceImpl implements ChatStreamService {

    private final ConversationMapper conversationMapper;
    private final MessageMapper messageMapper;
    private final ChatPersistenceService chatPersistenceService;
    private final ConversationContextService conversationContextService;
    private final ConversationLifecycle conversationLifecycle;
    private final AiService aiService;
    private final QaUnansweredService qaUnansweredService;
    private final ObjectMapper objectMapper;
    /** Spring Boot 自动配置的 applicationTaskExecutor */
    private final TaskExecutor taskExecutor;

    /** SSE 连接超时: 取 5 分钟（LLM 生成可能十余秒, 默认超时会掐断长回答） */
    private static final long SSE_TIMEOUT_MS = 5 * 60 * 1000L;

    @Override
    public SseEmitter streamAnswer(Long userId, Long conversationId, String content) {
        // 1. 归属校验: conversationId 由前端传入可被伪造 —— 只能对自己的会话发起流式问答
        Conversation conversation = conversationMapper.selectById(conversationId);
        if (conversation == null) {
            throw new BusinessException(ErrorCode.INVALID_PARAMS, "会话不存在");
        }
        if (!conversation.getUserId().equals(userId)) {
            throw new BusinessException(ErrorCode.FORBIDDEN);
        }

        // 2. tx1: 用户消息先落库并提交 —— 生成失败/断开也不会丢用户输入
        chatPersistenceService.saveUserMessage(conversationId, userId, content);

        // 3. 首条消息触发标题生成（@Async, 与同步链路行为一致）
        Long msgCount = messageMapper.selectCount(new LambdaQueryWrapper<Message>()
                .eq(Message::getConversationId, conversationId));
        if (msgCount == 1) {
            aiService.generateTitle(conversationId, content);
        }

        // 4. 构建 SSE 并交由独立线程执行转发
        SseEmitter emitter = new SseEmitter(SSE_TIMEOUT_MS);
        taskExecutor.execute(() -> doStream(emitter, userId, conversationId, content));
        return emitter;
    }

    /**
     * 转发 Python 事件流并在结束后落库。
     */
    private void doStream(SseEmitter emitter, Long userId, Long conversationId, String content) {
        SseAnswerCompletion completion = new SseAnswerCompletion(objectMapper, "unknown");
        AtomicBoolean clientGone = new AtomicBoolean(false);
        try {
            if (!conversationLifecycle.isActive(conversationId, userId)) {
                throw new BusinessException(ErrorCode.INVALID_PARAMS, "会话已删除");
            }
            String conversationContext = conversationContextService.buildPromptContext(
                    conversationId, userId, content);
            if (!conversationLifecycle.isActive(conversationId, userId)) {
                throw new BusinessException(ErrorCode.INVALID_PARAMS, "会话已删除");
            }
            aiService.askStream(content, conversationContext, userId, conversationId, event -> {
                // Continue validating upstream even after the client disconnects.
                boolean forward = completion.accept(event);
                if (forward && !clientGone.get()) {
                    try {
                        Map<String, Object> outward = "error".equals(event.get("type"))
                                ? Map.of("type", "error", "content", "流式回答未完整结束") : event;
                        emitter.send(SseEmitter.event().data(objectMapper.writeValueAsString(outward)));
                    } catch (Exception sendEx) {
                        clientGone.set(true);
                        log.info("SSE 客户端已断开 - conversationId: {}", conversationId);
                    }
                }
            });

            if (!completion.isComplete()) {
                if (!clientGone.get()) {
                    if (!completion.hasUpstreamError()) {
                        emitter.send(SseEmitter.event().data(objectMapper.writeValueAsString(
                                Map.of("type", "error", "content", "流式回答未完整结束"))));
                    }
                    emitter.complete();
                }
                return;
            }

            Message saved = persistAnswer(userId, conversationId, content,
                    completion.answer(), completion.sourcesJson(), completion.taskType());
            if (!clientGone.get()) {
                if (saved.getId() != null && saved.getId() > 0) {
                    emitter.send(SseEmitter.event().data(objectMapper.writeValueAsString(
                            Map.of("type", "saved", "messageId", saved.getId(),
                                    "persistedMessageId", saved.getPersistedMessageId()))));
                }
                emitter.complete();
            }
        } catch (Exception e) {
            // Never persist a partial answer or retry an uncertain transaction.
            log.error("流式回答失败 - conversationId: {}, error: {}", conversationId, e.getClass().getSimpleName());
            if (!clientGone.get()) {
                try {
                    if (!completion.hasUpstreamError()) {
                        emitter.send(SseEmitter.event().data(objectMapper.writeValueAsString(
                                Map.of("type", "error", "content", "流式回答未完整结束"))));
                    }
                    emitter.complete();
                } catch (Exception ignored) {
                    // Client may have disconnected during terminal error delivery.
                }
            }
        }
    }


    /**
     * 落库回答（tx2）。空内容不落库（避免产生空白消息）。
     *
     * @return 已保存的消息; 内容为空时返回空 Message 对象（不落库）
     */
    private Message persistAnswer(Long userId, Long conversationId, String question,
                                  String answer, String sourcesJson, String taskType) {
        if (answer == null || answer.isEmpty()) {
            log.info("流式回答为空, 跳过落库 - conversationId: {}", conversationId);
            return new Message();
        }
        Message saved = chatPersistenceService.saveAssistantMessage(
                conversationId, userId, question, answer, sourcesJson, taskType);
        // Only record the outcome after the owned conversation has accepted the answer.
        if (answer.contains("抱歉") || answer.contains("无法回答")) {
            qaUnansweredService.recordUnansweredQuestion(question);
        }
        return saved;
    }

}
