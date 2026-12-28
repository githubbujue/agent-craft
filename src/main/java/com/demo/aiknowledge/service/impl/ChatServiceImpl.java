package com.demo.aiknowledge.service.impl;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.demo.aiknowledge.common.ErrorCode;
import com.demo.aiknowledge.common.SecurityUtils;
import com.demo.aiknowledge.config.CacheConfig;
import com.demo.aiknowledge.dto.AiResponse;
import com.demo.aiknowledge.entity.Conversation;
import com.demo.aiknowledge.entity.ConversationContext;
import com.demo.aiknowledge.entity.Message;
import com.demo.aiknowledge.entity.QaLog;
import com.demo.aiknowledge.exception.BusinessException;
import com.demo.aiknowledge.mapper.ConversationMapper;
import com.demo.aiknowledge.mapper.ConversationContextMapper;
import com.demo.aiknowledge.mapper.MessageMapper;
import com.demo.aiknowledge.mapper.QaLogMapper;
import com.demo.aiknowledge.service.AiService;
import com.demo.aiknowledge.service.CacheService;
import com.demo.aiknowledge.service.ChatPersistenceService;
import com.demo.aiknowledge.service.ChatService;
import com.demo.aiknowledge.service.ConversationContextService;
import com.demo.aiknowledge.service.ConversationLifecycle;
import com.demo.aiknowledge.service.QaUnansweredService;
import com.fasterxml.jackson.databind.ObjectMapper;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

import java.time.LocalDateTime;
import java.util.List;

@Service
@Slf4j
@RequiredArgsConstructor
public class ChatServiceImpl implements ChatService {

    private final ConversationMapper conversationMapper;
    private final MessageMapper messageMapper;
    private final QaLogMapper qaLogMapper;
    private final AiService aiService;
    private final QaUnansweredService qaUnansweredService;
    private final ConversationContextService conversationContextService;
    private final ObjectMapper objectMapper;
    private final CacheService cacheService;
    /** 短事务持久化服务（拆分事务边界, 详见其接口文档） */
    private final ChatPersistenceService chatPersistenceService;
    private final ConversationContextMapper conversationContextMapper;
    private final ConversationLifecycle conversationLifecycle;
    private final com.demo.aiknowledge.service.KnowledgeBaseService knowledgeBaseService;

    @Override
    public Conversation createConversation(Long userId, String title) {
        Conversation conversation = new Conversation();
        conversation.setUserId(userId);
        conversation.setTitle(title != null ? title : "New Chat " + LocalDateTime.now());
        conversation.setCreateTime(LocalDateTime.now());
        conversationMapper.insert(conversation);
        return conversation;
    }

    @Override
    public List<Conversation> getHistory(Long userId) {
        return conversationMapper.selectList(new LambdaQueryWrapper<Conversation>()
                .eq(Conversation::getUserId, userId)
                .orderByDesc(Conversation::getIsPinned) // 先按置顶排序
                .orderByDesc(Conversation::getCreateTime)); // 再按时间排序
    }

    @Override
    public Conversation updateConversation(Long conversationId, String title, Boolean isPinned) {
        Conversation conversation = conversationMapper.selectById(conversationId);
        if (conversation == null) {
            throw new BusinessException(ErrorCode.INVALID_PARAMS, "会话不存在");
        }
        // 归属校验: 禁止改名/置顶他人会话
        SecurityUtils.checkOwnership(conversation.getUserId());

        if (title != null) {
            conversation.setTitle(title);
        }
        if (isPinned != null) {
            conversation.setIsPinned(isPinned);
        }
        conversationMapper.updateById(conversation);
        return conversation;
    }

    @Override
    public Message sendMessage(Long userId, Long conversationId, String content) {
        return sendMessage(userId, conversationId, content, null, null);
    }

    @Override
    public Message sendMessage(Long userId, Long conversationId, String content, List<Long> kbIds, String kbMode) {
        // 0. 归属校验: conversationId 由前端传入, 可被伪造 —— 只能向自己的会话发消息。
        //    userId 由 Controller 从 JWT 提取（可信）, conversation 归属从数据库读取（可信）。
        Conversation conversation = conversationMapper.selectById(conversationId);
        if (conversation == null) {
            throw new BusinessException(ErrorCode.INVALID_PARAMS, "会话不存在");
        }
        if (!conversation.getUserId().equals(userId)) {
            throw new BusinessException(ErrorCode.FORBIDDEN);
        }

        // 1. 短事务①: 用户消息先落库并立即提交
        //    即使后续 AI 调用失败, 用户输入也不会丢（不会出现"消息凭空消失"）
        List<Long> scope = com.demo.aiknowledge.service.ChatKnowledgeScope.select(knowledgeBaseService, kbIds, kbMode, userId, false);
        boolean privateContext = com.demo.aiknowledge.service.ChatKnowledgeScope.markPrivate(
                conversationMapper, conversationLifecycle, conversation, userId, knowledgeBaseService.isPersonalScope(scope));
        chatPersistenceService.saveUserMessage(conversationId, userId, content);

        // 2. 首条消息 → 异步生成标题（@Async, 不阻塞本线程）
        Long msgCount = messageMapper.selectCount(new LambdaQueryWrapper<Message>()
                .eq(Message::getConversationId, conversationId));
        if (msgCount == 1) { // 明确判断是否为第一条消息
             // 异步生成标题，避免阻塞
             aiService.generateTitle(conversationId, content);
        }

        // 3. 构建对话上下文 = 当前会话更早对话的摘要 + 可能相关的历史会话
        //    最近几轮的原文由 Python 侧从 Redis 读取; 两边都传原文会在同一个 Prompt 里重复。
        //    与流式链路共用 buildPromptContext, 避免"改一份忘一份"
        String conversationContext = conversationContextService.buildPromptContext(
                conversationId, userId, content);
        log.debug("对话上下文构建完成，长度: {}", conversationContext.length());
        if (!conversationLifecycle.isActive(conversationId, userId)) {
            throw new BusinessException(ErrorCode.INVALID_PARAMS, "会话已删除");
        }

        // 4. 调用 AI 服务获取回答 —— 在事务之外执行
        //    此处是 HTTP + LLM 调用(5-15秒), 不再占用数据库连接与行锁;
        //    失败时仅记录日志并向上抛出, 不产生"用户消息被回滚但 Python 侧记忆已写入"的跨系统不一致
        AiResponse aiResponse;
        try {
            aiResponse = aiService.ask(content, conversationContext, userId, conversationId, scope, kbMode, privateContext);
        } catch (Exception e) {
            log.error("AI 服务调用失败, 用户消息已持久化 - conversationId: {}, error: {}",
                    conversationId, e.getMessage());
            throw e;
        }
        String answer = aiResponse.getAnswer();
        String sourcesJson = null;
        String taskType = aiResponse.getTaskType();

        if (aiResponse.getSources() != null && !aiResponse.getSources().isEmpty()) {
            try {
                sourcesJson = objectMapper.writeValueAsString(aiResponse.getSources());
            } catch (Exception e) {
                log.error("Failed to serialize sources", e);
            }
        }

        // 5. 短事务②: 再锁会话并确认仍存在，禁止晚到回答重建已删除会话。
        Message saved = chatPersistenceService.saveAssistantMessage(
                conversationId, userId, content, answer, sourcesJson, taskType);
        if (!privateContext && !Boolean.TRUE.equals(saved.getPrivateContext()) && (aiResponse.getSources() == null || aiResponse.getSources().isEmpty())
                && answer != null && (answer.contains("抱歉") || answer.contains("无法回答"))) {
            qaUnansweredService.recordUnansweredQuestion(content);
        }
        return saved;
    }

    @Override
    public List<Message> getMessages(Long conversationId) {
        // 归属校验: 禁止通过遍历 conversationId 读取他人会话内容（水平越权）
        Conversation conversation = conversationMapper.selectById(conversationId);
        if (conversation == null) {
            throw new BusinessException(ErrorCode.INVALID_PARAMS, "会话不存在");
        }
        SecurityUtils.checkOwnership(conversation.getUserId());

        // 使用对话上下文服务获取消息，支持滑动窗口和缓存
        return conversationContextService.getConversationContext(conversationId, 20);
    }

    @Override
    @Transactional
    public void deleteConversation(Long conversationId) {
        Long owner = SecurityUtils.getCurrentUserId();
        // Row lock serializes deletion with all message, summary and cache writes.
        conversationLifecycle.requireOwnedForUpdate(conversationId, owner);
        messageMapper.delete(new LambdaQueryWrapper<Message>().eq(Message::getConversationId, conversationId));
        // Summary and its recall vector are in the same context row.
        conversationContextMapper.delete(new LambdaQueryWrapper<ConversationContext>()
                .eq(ConversationContext::getConversationId, conversationId));
        int deleted = conversationMapper.delete(new LambdaQueryWrapper<Conversation>()
                .eq(Conversation::getId, conversationId).eq(Conversation::getUserId, owner));
        if (deleted != 1) {
            throw new BusinessException(ErrorCode.INVALID_PARAMS, "会话不存在");
        }
        conversationLifecycle.clearAfterCommit(conversationId);
    }

    @Override
    @Transactional
    public Message submitFeedback(Long messageId, String feedbackType) {
        if (messageId == null || messageId <= 0
                || (!"like".equals(feedbackType) && !"dislike".equals(feedbackType))) {
            throw new BusinessException(ErrorCode.INVALID_PARAMS, "无效的消息或反馈类型");
        }

        Message message = messageMapper.selectById(messageId);
        if (message == null) {
            throw new BusinessException(ErrorCode.INVALID_PARAMS, "消息不存在");
        }
        Long owner = SecurityUtils.getCurrentUserId();
        // Same parent row lock as deletion and persistence: an owned assistant
        // message cannot disappear during the two feedback updates.
        conversationLifecycle.requireOwnedForUpdate(message.getConversationId(), owner);
        if (!"assistant".equals(message.getRole())) {
            throw new BusinessException(ErrorCode.INVALID_PARAMS, "只能反馈助手回答");
        }

        LocalDateTime now = LocalDateTime.now();
        int changed = messageMapper.update(null, new LambdaUpdateWrapper<Message>()
                .eq(Message::getId, messageId)
                .eq(Message::getConversationId, message.getConversationId())
                .eq(Message::getRole, "assistant")
                .set(Message::getFeedbackType, feedbackType)
                .set(Message::getFeedbackTime, now));
        if (changed != 1) {
            throw new BusinessException(ErrorCode.INVALID_PARAMS, "消息不存在或反馈未保存");
        }

        // Match only the persisted assistant id AND its verified owner.
        // NULL legacy associations intentionally remain NULL and unchanged.
        int linked = qaLogMapper.update(null, new LambdaUpdateWrapper<QaLog>()
                .eq(QaLog::getMessageId, messageId)
                .eq(QaLog::getUserId, owner)
                .set(QaLog::getFeedbackType, feedbackType)
                .set(QaLog::getFeedbackTime, now));
        if (linked > 1) {
            throw new IllegalStateException("Multiple QA logs linked to one assistant message");
        }
        if (linked == 0) {
            log.debug("No linked QA log changed for assistant messageId={}", messageId);
        }

        message.setFeedbackType(feedbackType);
        message.setFeedbackTime(now);
        // Do not publish an uncommitted feedback snapshot into conversation cache.
        String cacheKey = String.valueOf(message.getConversationId());
        if (TransactionSynchronizationManager.isSynchronizationActive()) {
            TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
                @Override
                public void afterCommit() {
                    try {
                        cacheService.delete(CacheConfig.CacheConstants.CACHE_CONVERSATION_CONTEXT, cacheKey);
                    } catch (Exception e) {
                        log.warn("Feedback cache invalidation failed - conversationId={}", cacheKey, e);
                    }
                }
            });
        }
        return message;
    }
}
