package com.demo.aiknowledge.service.impl;

import com.demo.aiknowledge.entity.Message;
import com.demo.aiknowledge.entity.QaLog;
import com.demo.aiknowledge.mapper.MessageMapper;
import com.demo.aiknowledge.mapper.QaLogMapper;
import com.demo.aiknowledge.service.ChatPersistenceService;
import com.demo.aiknowledge.service.ConversationContextService;
import com.demo.aiknowledge.service.ConversationLifecycle;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDateTime;

/**
 * 聊天消息持久化服务实现 —— 每个方法一个独立短事务
 *
 * 事务边界说明见 {@link ChatPersistenceService} 接口文档。
 */
@Service
@Slf4j
@RequiredArgsConstructor
public class ChatPersistenceServiceImpl implements ChatPersistenceService {

    private final MessageMapper messageMapper;
    private final QaLogMapper qaLogMapper;
    private final ConversationContextService conversationContextService;
    private final ConversationLifecycle conversationLifecycle;

    @Override
    @Transactional
    public Message saveUserMessage(Long conversationId, Long userId, String content) {
        conversationLifecycle.requireOwnedForUpdate(conversationId, userId);
        Message userMsg = new Message();
        userMsg.setConversationId(conversationId);
        userMsg.setRole("user");
        userMsg.setContent(content);
        userMsg.setCreateTime(LocalDateTime.now());
        messageMapper.insert(userMsg);

        // 更新会话上下文（同事务内读缓存/回源可见刚插入的消息, 按 id 去重防重复追加）
        conversationContextService.updateConversationContext(conversationId, userId, userMsg);
        log.debug("User message persisted - conversationId: {}, messageId: {}", conversationId, userMsg.getId());
        return userMsg;
    }

    @Override
    @Transactional
    public Message saveAssistantMessage(Long conversationId, Long userId, String question,
                                        String answer, String sourcesJson, String taskType) {
        com.demo.aiknowledge.entity.Conversation row = conversationLifecycle.requireOwnedForUpdate(conversationId, userId);
        boolean privateContext = row != null && Boolean.TRUE.equals(row.getPrivateContext());
        Message aiMsg = new Message();
        aiMsg.setConversationId(conversationId);
        aiMsg.setRole("assistant");
        aiMsg.setContent(answer);
        aiMsg.setPrivateContext(privateContext);
        aiMsg.setSources(sourcesJson);
        aiMsg.setTaskType(taskType);
        aiMsg.setCreateTime(LocalDateTime.now());
        if (messageMapper.insert(aiMsg) != 1 || aiMsg.getId() == null || aiMsg.getId() <= 0) {
            throw new IllegalStateException("Assistant message was not persisted with a generated id");
        }

        conversationContextService.updateConversationContext(conversationId, userId, aiMsg);

        QaLog qaLog = new QaLog();
        qaLog.setUserId(userId);
        qaLog.setMessageId(aiMsg.getId());
        qaLog.setQuestion(question);
        qaLog.setAnswer(answer);
        qaLog.setPrivateContext(privateContext);
        qaLog.setCreateTime(LocalDateTime.now());
        // Both inserts and the conversation update share this transaction.
        // Never leave a saved assistant message without its exact QA log.
        if (qaLogMapper.insert(qaLog) != 1) {
            throw new IllegalStateException("Assistant QA log was not persisted");
        }

        log.debug("Assistant message persisted - conversationId: {}, messageId: {}", conversationId, aiMsg.getId());
        return aiMsg;
    }
}
