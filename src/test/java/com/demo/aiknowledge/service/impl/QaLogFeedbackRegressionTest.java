package com.demo.aiknowledge.service.impl;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.conditions.Wrapper;
import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.demo.aiknowledge.common.ErrorCode;
import com.demo.aiknowledge.config.CacheConfig;
import com.demo.aiknowledge.controller.ChatController;
import com.demo.aiknowledge.entity.Message;
import com.demo.aiknowledge.entity.QaLog;
import com.demo.aiknowledge.exception.BusinessException;
import com.demo.aiknowledge.exception.GlobalExceptionHandler;
import com.demo.aiknowledge.mapper.*;
import com.demo.aiknowledge.service.*;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.*;
import org.mockito.ArgumentCaptor;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

import java.time.LocalDateTime;
import java.util.List;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

class QaLogFeedbackRegressionTest {
    private static final Long OWNER=42L, CID=71L, MID=991L;
    private final MessageMapper messages=mock(MessageMapper.class);
    private final QaLogMapper logs=mock(QaLogMapper.class);
    private final ConversationLifecycle lifecycle=mock(ConversationLifecycle.class);
    private final ConversationContextService contexts=mock(ConversationContextService.class);
    private final CacheService cache=mock(CacheService.class);
    private final ChatPersistenceServiceImpl persistence=new ChatPersistenceServiceImpl(messages,logs,contexts,lifecycle);
    private final ChatServiceImpl chat=new ChatServiceImpl(mock(ConversationMapper.class),messages,logs,
            mock(AiService.class),mock(QaUnansweredService.class),contexts,new ObjectMapper(),cache,
            persistence,mock(ConversationContextMapper.class),lifecycle,mock(com.demo.aiknowledge.service.KnowledgeBaseService.class));

    @BeforeAll static void metadata() {
        var assistant=new MapperBuilderAssistant(new MybatisConfiguration(),"");
        TableInfoHelper.initTableInfo(assistant,Message.class);
        TableInfoHelper.initTableInfo(assistant,QaLog.class);
    }

    @BeforeEach void auth() {
        SecurityContextHolder.getContext().setAuthentication(new UsernamePasswordAuthenticationToken(
                OWNER.toString(),"",List.of(new SimpleGrantedAuthority("ROLE_USER"))));
    }

    @AfterEach void clean() {
        SecurityContextHolder.clearContext();
        if (TransactionSynchronizationManager.isSynchronizationActive()) {
            TransactionSynchronizationManager.clearSynchronization();
        }
    }

    private void mockInsert() {
        when(messages.insert(any(Message.class))).thenAnswer(inv -> {
            Message msg=inv.getArgument(0); msg.setId(MID); return 1;
        });
    }

    @Test void assistantAndLogShareGeneratedIdAndOwner() {
        mockInsert();
        when(logs.insert(any(QaLog.class))).thenReturn(1);
        Message saved=persistence.saveAssistantMessage(CID,OWNER,"synthetic question","identical answer",null,"knowledge_qa");
        ArgumentCaptor<QaLog> log=ArgumentCaptor.forClass(QaLog.class);
        verify(logs).insert(log.capture());
        assertEquals(MID,saved.getId());
        assertEquals(MID,log.getValue().getMessageId());
        assertEquals(OWNER,log.getValue().getUserId());
        verify(lifecycle).requireOwnedForUpdate(CID,OWNER);
    }

    @Test void noGeneratedIdNeverCreatesUnlinkedAssistantLog() {
        when(messages.insert(any(Message.class))).thenReturn(1);
        assertThrows(IllegalStateException.class,()->persistence.saveAssistantMessage(CID,OWNER,"q","a",null,"knowledge_qa"));
        verifyNoInteractions(logs,contexts);
    }

    @Test void logWriteFailurePropagatesToTransactionalCaller() {
        mockInsert();
        when(logs.insert(any(QaLog.class))).thenReturn(0);
        assertThrows(IllegalStateException.class,()->persistence.saveAssistantMessage(CID,OWNER,"q","a",null,"knowledge_qa"));
    }

    private Message existing(String role) {
        Message msg=new Message();msg.setId(MID);msg.setConversationId(CID);
        msg.setRole(role);msg.setContent("identical answer");
        when(messages.selectById(MID)).thenReturn(msg);
        return msg;
    }

    @SuppressWarnings({"rawtypes","unchecked"})
    @Test void actualFeedbackEndpointScopesUpdateByIdAndOwnerNeverText() throws Exception {
        existing("assistant");
        when(messages.update(isNull(),any(Wrapper.class))).thenReturn(1);
        when(logs.update(isNull(),any(Wrapper.class))).thenReturn(1);
        TransactionSynchronizationManager.initSynchronization();
        MockMvc mvc=MockMvcBuilders.standaloneSetup(new ChatController(chat,mock(ChatStreamService.class)))
                .setControllerAdvice(new GlobalExceptionHandler()).build();
        mvc.perform(post("/api/chat/messages/feedback").contentType("application/json")
                        .content("{\"messageId\":\"991\",\"feedbackType\":\"like\"}"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.data.persistedMessageId").value("991"));
        ArgumentCaptor<LambdaUpdateWrapper<QaLog>> wrapper=ArgumentCaptor.forClass((Class) LambdaUpdateWrapper.class);
        verify(logs).update(isNull(),wrapper.capture());
        LambdaUpdateWrapper<QaLog> w=wrapper.getValue();
        assertTrue(w.getSqlSegment().contains("message_id"));
        assertTrue(w.getSqlSegment().contains("user_id"));
        assertFalse(w.getSqlSegment().contains("answer"));
        assertTrue(w.getParamNameValuePairs().containsValue(MID));
        assertTrue(w.getParamNameValuePairs().containsValue(OWNER));
        verify(logs,never()).selectOne(any(Wrapper.class));
        verify(lifecycle).requireOwnedForUpdate(CID,OWNER);
        verifyNoInteractions(cache);
        TransactionSynchronizationManager.getSynchronizations().forEach(TransactionSynchronization::afterCommit);
        verify(cache).delete(CacheConfig.CacheConstants.CACHE_CONVERSATION_CONTEXT,CID.toString());
    }

    @Test void legacyUnlinkedMessageStillAcceptsFeedbackWithoutGuessingLog() {
        existing("assistant");
        when(messages.update(isNull(),any(Wrapper.class))).thenReturn(1);
        when(logs.update(isNull(),any(Wrapper.class))).thenReturn(0);
        Message result=chat.submitFeedback(MID,"dislike");
        assertEquals("dislike",result.getFeedbackType());
        assertNotNull(result.getFeedbackTime());
        verify(logs,never()).selectOne(any(Wrapper.class));
    }

    @Test void wrongOwnerAndUserMessageCannotChangeFeedback() {
        existing("assistant");
        doThrow(new BusinessException(ErrorCode.FORBIDDEN)).when(lifecycle).requireOwnedForUpdate(CID,OWNER);
        assertThrows(BusinessException.class,()->chat.submitFeedback(MID,"like"));
        verify(messages,never()).update(any(),any(Wrapper.class));
        verifyNoInteractions(logs,cache);

        reset(lifecycle,messages);
        existing("user");
        assertThrows(BusinessException.class,()->chat.submitFeedback(MID,"like"));
        verify(messages,never()).update(any(),any(Wrapper.class));
        verifyNoInteractions(logs,cache);
    }

    @Test void invalidFeedbackNeverQueriesDatabase() {
        assertThrows(BusinessException.class,()->chat.submitFeedback(MID,"invalid"));
        assertThrows(BusinessException.class,()->chat.submitFeedback(0L,"like"));
        verifyNoInteractions(messages,logs,lifecycle,cache);
    }

    @Test void decimalIdDoesNotLoseLongPrecision() throws Exception {
        Message msg=new Message();
        msg.setId(9007199254740993L);
        ObjectMapper mapper=new ObjectMapper();
        assertEquals("9007199254740993",mapper.readTree(mapper.writeValueAsString(msg))
                .get("persistedMessageId").asText());
        assertEquals(msg.getId(),mapper.readValue(mapper.writeValueAsString(msg),Message.class).getId());
    }
}
