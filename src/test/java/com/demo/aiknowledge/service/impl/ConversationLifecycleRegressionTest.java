package com.demo.aiknowledge.service.impl;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.conditions.Wrapper;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.demo.aiknowledge.common.ErrorCode;
import com.demo.aiknowledge.config.CacheConfig;
import com.demo.aiknowledge.controller.ChatController;
import com.demo.aiknowledge.entity.Conversation;
import com.demo.aiknowledge.entity.ConversationContext;
import com.demo.aiknowledge.entity.Message;
import com.demo.aiknowledge.exception.BusinessException;
import com.demo.aiknowledge.exception.GlobalExceptionHandler;
import com.demo.aiknowledge.mapper.ConversationMapper;
import com.demo.aiknowledge.mapper.ConversationContextMapper;
import com.demo.aiknowledge.mapper.MessageMapper;
import com.demo.aiknowledge.mapper.QaLogMapper;
import com.demo.aiknowledge.service.*;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.*;
import org.mockito.InOrder;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.SimpleTransactionStatus;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

import java.util.List;
import java.util.Optional;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

class ConversationLifecycleRegressionTest {
    private static final Long CID = 901L, OWNER = 902L, OTHER = 903L;
    private final ConversationMapper conversations = mock(ConversationMapper.class);
    private final ConversationContextMapper contexts = mock(ConversationContextMapper.class);
    private final MessageMapper messages = mock(MessageMapper.class);
    private final QaLogMapper logs = mock(QaLogMapper.class);
    private final CacheService cache = mock(CacheService.class);
    private final StringRedisTemplate redis = mock(StringRedisTemplate.class);
    private final PlatformTransactionManager tx = mock(PlatformTransactionManager.class);
    private final SummaryGenerator summary = mock(SummaryGenerator.class);
    private final EmbeddingClient embedding = mock(EmbeddingClient.class);
    private final ConversationLifecycle lifecycle = new ConversationLifecycle(conversations, tx, cache, redis);
    private final ConversationContextServiceImpl contextService = new ConversationContextServiceImpl(
            messages, contexts, cache, new ObjectMapper(), redis, summary, embedding, lifecycle);
    private final ChatPersistenceServiceImpl persistence = new ChatPersistenceServiceImpl(
            messages, logs, contextService, lifecycle);
    private final ChatServiceImpl chat = new ChatServiceImpl(conversations, messages, logs,
            mock(AiService.class), mock(QaUnansweredService.class), contextService,
            new ObjectMapper(), cache, persistence, contexts, lifecycle, mock(KnowledgeBaseService.class));
    private MockMvc mvc;

    @BeforeAll static void tableMetadata() {
        var assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Conversation.class);
        TableInfoHelper.initTableInfo(assistant, ConversationContext.class);
        TableInfoHelper.initTableInfo(assistant, Message.class);
    }

    @BeforeEach void setUp() {
        when(tx.getTransaction(any())).thenAnswer(x -> new SimpleTransactionStatus());
        SecurityContextHolder.getContext().setAuthentication(new UsernamePasswordAuthenticationToken(
                OWNER.toString(), "", List.of(new SimpleGrantedAuthority("ROLE_USER"))));
        mvc = MockMvcBuilders.standaloneSetup(new ChatController(chat, mock(ChatStreamService.class)))
                .setControllerAdvice(new GlobalExceptionHandler()).build();
    }

    @AfterEach void tearDown() {
        if (TransactionSynchronizationManager.isSynchronizationActive()) {
            TransactionSynchronizationManager.clearSynchronization();
        }
        SecurityContextHolder.clearContext();
    }

    private Conversation parent(Long id, Long owner) {
        Conversation row = new Conversation();
        row.setId(id); row.setUserId(owner);
        return row;
    }

    private void allowDelete() {
        when(conversations.lockById(CID)).thenReturn(parent(CID, OWNER));
        when(conversations.delete(any(Wrapper.class))).thenReturn(1);
        TransactionSynchronizationManager.initSynchronization();
    }

    @Test void actualDeleteEndpointClearsOnlyOwnedConversationAfterCommit() throws Exception {
        allowDelete();
        mvc.perform(delete("/api/chat/conversations/" + CID))
                .andExpect(status().isOk()).andExpect(jsonPath("$.code").value(200));
        InOrder ordered = inOrder(conversations, messages, contexts);
        ordered.verify(conversations).lockById(CID);
        ordered.verify(messages).delete(any(Wrapper.class));
        ordered.verify(contexts).delete(any(Wrapper.class));
        ordered.verify(conversations).delete(any(Wrapper.class));
        verifyNoInteractions(cache, redis, logs);
        List<TransactionSynchronization> callbacks = TransactionSynchronizationManager.getSynchronizations();
        assertEquals(1, callbacks.size());
        callbacks.forEach(TransactionSynchronization::afterCommit);
        verify(cache).delete(CacheConfig.CacheConstants.CACHE_CONVERSATION_CONTEXT, CID.toString());
        verify(redis).delete(List.of("conv:ctx:" + CID, "conv:ctx:conv:ctx:" + CID,
                "conv:summary:" + CID, "conversation:" + CID + ":messages", "conversation:" + CID + ":summary"));
        verifyNoInteractions(logs); // unscoped QA history is not deleted by text matching
    }

    @Test void unauthorizedDeleteCannotTouchRowsOrCaches() throws Exception {
        when(conversations.lockById(CID)).thenReturn(parent(CID, OTHER));
        TransactionSynchronizationManager.initSynchronization();
        mvc.perform(delete("/api/chat/conversations/" + CID))
                .andExpect(status().isOk()).andExpect(jsonPath("$.code").value(ErrorCode.FORBIDDEN.getCode()));
        verify(conversations, never()).delete(any(Wrapper.class));
        verifyNoInteractions(messages, contexts, cache, redis, logs);
        assertTrue(TransactionSynchronizationManager.getSynchronizations().isEmpty());
    }

    @Test void failedDbDeletionDoesNotScheduleCacheCleanup() {
        allowDelete();
        when(contexts.delete(any(Wrapper.class))).thenThrow(new IllegalStateException("synthetic DB failure"));
        assertThrows(IllegalStateException.class, () -> chat.deleteConversation(CID));
        assertTrue(TransactionSynchronizationManager.getSynchronizations().isEmpty());
        verifyNoInteractions(cache, redis);
    }

    @Test void cacheFailureAfterCommitDoesNotPermitStaleReads() {
        allowDelete();
        chat.deleteConversation(CID);
        when(redis.delete(anyCollection())).thenThrow(new IllegalStateException("synthetic Redis outage"));
        assertDoesNotThrow(() -> TransactionSynchronizationManager.getSynchronizations()
                .forEach(TransactionSynchronization::afterCommit));
        when(conversations.lockById(CID)).thenReturn(null);
        assertTrue(contextService.getConversationContext(CID, 20).isEmpty());
        assertNull(contextService.getConversationSummaryIfPresent(CID));
        verify(cache, never()).get(anyString(), anyString(), any());
        verify(redis, never()).opsForValue();
    }

    @Test void lateAssistantAndUserWritesCannotRecreateDeletedConversation() {
        when(conversations.lockById(CID)).thenReturn(null);
        assertThrows(BusinessException.class, () -> persistence.saveUserMessage(CID, OWNER, "synthetic"));
        assertThrows(BusinessException.class, () ->
                persistence.saveAssistantMessage(CID, OWNER, "q", "a", null, "knowledge_qa"));
        verifyNoInteractions(messages, contexts, logs, cache, redis);
    }

    @Test void deletedConversationCannotLazyCreateOrReadContext() {
        when(conversations.lockById(CID)).thenReturn(null);
        contextService.triggerSummaryIfNeeded(CID);
        contextService.adjustContextWindowSize(CID, 10);
        contextService.saveLongTermMemory(CID, OWNER);
        assertEquals("", contextService.generateConversationSummary(CID));
        assertNull(contextService.getConversationSummaryIfPresent(CID));
        verifyNoInteractions(contexts, messages, cache, redis, summary, embedding);
    }

    @Test void lateSummaryAfterDeletionDiscardsResult() {
        ConversationContext ctx = new ConversationContext();
        ctx.setId(11L); ctx.setConversationId(CID); ctx.setUserId(OWNER);
        ctx.setSummaryVersion(1); ctx.setSummaryStatus("generating");
        when(conversations.lockById(CID)).thenReturn(parent(CID, OWNER), null);
        when(conversations.selectById(CID)).thenReturn(parent(CID, OWNER));
        when(contexts.selectOne(any(Wrapper.class))).thenReturn(ctx);
        Message msg = new Message(); msg.setId(1L); msg.setRole("user"); msg.setContent("synthetic summary");
        when(messages.selectList(any(Wrapper.class))).thenReturn(List.of(msg));
        when(summary.summarize(eq(CID), any(), anyList())).thenReturn(Optional.of("synthetic summary"));
        ReflectionTestUtils.invokeMethod(contextService, "runSummaryTask", CID);
        verify(summary).summarize(eq(CID), any(), anyList());
        verify(contexts, never()).update(any(), any(Wrapper.class));
        verify(contexts, never()).insert(any(ConversationContext.class));
        verifyNoInteractions(redis);
    }

    @Test void crossConversationRecallRechecksPrivateFlagAfterCandidateSelection() {
        ConversationContext stale = new ConversationContext();
        stale.setId(1L); stale.setConversationId(CID); stale.setUserId(OWNER);
        stale.setSummary("synthetic private content");
        when(contexts.selectActiveRecallCandidates(OWNER, 999L, 20)).thenReturn(List.of(stale));
        Conversation privateParent = parent(CID, OWNER);
        privateParent.setPrivateContext(true);
        when(conversations.selectById(CID)).thenReturn(privateParent);
        assertTrue(contextService.findSimilarConversations(OWNER, 999L, "synthetic private content", 3).isEmpty());
    }

    @Test void crossConversationRecallRechecksParentOwnerAfterCandidateSelection() {
        ConversationContext stale = new ConversationContext(), active = new ConversationContext();
        stale.setId(1L); stale.setConversationId(CID); stale.setUserId(OWNER);
        stale.setSummary("项目部署方案");
        active.setId(2L); active.setConversationId(OTHER); active.setUserId(OWNER);
        active.setSummary("项目部署方案");
        when(contexts.selectActiveRecallCandidates(OWNER, 999L, 20)).thenReturn(List.of(stale, active));
        when(conversations.selectById(CID)).thenReturn(null);
        when(conversations.selectById(OTHER)).thenReturn(parent(OTHER, OWNER));
        assertEquals(List.of(active), contextService.findSimilarConversations(OWNER, 999L, "项目部署方案", 3));
    }
}
