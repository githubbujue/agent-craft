package com.demo.aiknowledge.service.impl;

import com.demo.aiknowledge.entity.AdminConversation;
import com.demo.aiknowledge.entity.AdminMessage;
import com.demo.aiknowledge.entity.Message;
import com.demo.aiknowledge.mapper.*;
import com.demo.aiknowledge.service.*;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.MethodSource;
import org.springframework.core.task.TaskExecutor;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.web.client.RestTemplate;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

import java.io.IOException;
import java.util.List;
import java.util.Map;
import java.util.function.Consumer;
import java.util.stream.Stream;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

class SseCompletionRegressionTest {
    private static final Map<String,Object> TOKEN = Map.of("type", "token", "content", "partial");
    private static final Map<String,Object> END = Map.of("type", "end", "content", "complete answer");
    private static final Map<String,Object> SOURCES = Map.of("type", "sources", "sources", List.of(Map.of("doc_id", 9)), "task_type", "knowledge_qa");
    private static final Map<String,Object> ERROR = Map.of("type", "error", "content", "failure");
    private static final Map<String,Object> END_MAP = Map.of("type", "end", "content", Map.of("answer", "complete answer", "sources", List.of(), "task_type", "admin_copilot"));
    private final AiService ai = mock(AiService.class);
    private final ChatPersistenceService userPersistence = mock(ChatPersistenceService.class);
    private final AdminChatPersistenceService adminPersistence = mock(AdminChatPersistenceService.class);
    private final ConversationContextService context = mock(ConversationContextService.class);
    private final ConversationLifecycle lifecycle = mock(ConversationLifecycle.class);
    private final QaUnansweredService unanswered = mock(QaUnansweredService.class);
    private final SseEmitter emitter = mock(SseEmitter.class);
    private final ObjectMapper mapper = new ObjectMapper();
    private final AdminConversation conversation = new AdminConversation();

    private ChatStreamServiceImpl userService() {
        when(lifecycle.isActive(71L, 42L)).thenReturn(true);
        when(context.buildPromptContext(71L, 42L, "question")).thenReturn("");
        return new ChatStreamServiceImpl(mock(ConversationMapper.class), mock(MessageMapper.class),
                userPersistence, context, lifecycle, ai, unanswered, mapper, mock(TaskExecutor.class), mock(KnowledgeBaseService.class));
    }

    private AdminChatServiceImpl adminService() {
        conversation.setId(71L); conversation.setAdminId(42L);
        return new AdminChatServiceImpl(mock(AdminConversationMapper.class), mock(AdminMessageMapper.class),
                mock(RestTemplate.class), mapper, ai, adminPersistence, mock(TaskExecutor.class), mock(KnowledgeBaseService.class));
    }

    private void upstream(List<Map<String,Object>> events, boolean throwAfter) {
        doAnswer(inv -> {
            Consumer<Map<String,Object>> cb = inv.getArgument(7);
            events.forEach(cb);
            if (throwAfter) throw new IllegalStateException("synthetic upstream read failure");
            return null;
        }).when(ai).askStream(eq("question"), anyString(), eq(42L), eq(71L), eq(List.of(1L)), isNull(), eq(false), any());
        doAnswer(inv -> {
            Consumer<Map<String,Object>> cb = inv.getArgument(5);
            events.forEach(cb);
            if (throwAfter) throw new IllegalStateException("synthetic upstream read failure");
            return null;
        }).when(ai).askStreamForAdmin(eq("question"), anyString(), eq(42L), eq(List.of(1L)), isNull(), any());
    }

    private void runUser() {
        ReflectionTestUtils.invokeMethod(userService(), "doStream", emitter, 42L, 71L, "question", List.of(1L), null, false);
    }

    private void runAdmin() {
        ReflectionTestUtils.invokeMethod(adminService(), "doStream", emitter, conversation, "question", "", List.of(1L), null);
    }

    static Stream<List<Map<String,Object>>> invalid() {
        return Stream.of(List.of(TOKEN, ERROR), List.of(TOKEN), List.of(TOKEN, END, END),
                List.of(TOKEN, END, ERROR), List.of(TOKEN, END, TOKEN),
                List.of(Map.of("type","end","content","   ")),
                List.of(Map.of("type","end","content",Map.of("answer", "failed", "error", true))),
                List.of(Map.of("type","end","content",123)),
                List.of(TOKEN, Map.of("content","missing type"), END),
                List.of(TOKEN, END, SOURCES, SOURCES),
                List.of(TOKEN, Map.of("type","saved","messageId",1), END));
    }

    @ParameterizedTest
    @MethodSource("invalid")
    void userNeverPersistsInvalidCompletion(List<Map<String,Object>> events) {
        upstream(events, false); runUser();
        verifyNoInteractions(userPersistence, unanswered);
    }

    @ParameterizedTest
    @MethodSource("invalid")
    void adminNeverPersistsInvalidCompletion(List<Map<String,Object>> events) {
        upstream(events, false); runAdmin();
        verifyNoInteractions(adminPersistence);
    }

    @Test
    void userPersistsAuthoritativeEndAndTrailingSourcesOnce() throws Exception {
        upstream(List.of(TOKEN, END, SOURCES), false);
        Message saved = new Message(); saved.setId(99L);
        when(userPersistence.saveAssistantMessage(eq(71L), eq(42L), eq("question"), eq("complete answer"),
                eq("[{\"doc_id\":9}]"), eq("knowledge_qa"))).thenReturn(saved);
        runUser();
        verify(userPersistence).saveAssistantMessage(71L,42L,"question","complete answer","[{\"doc_id\":9}]","knowledge_qa");
        verifyNoMoreInteractions(userPersistence);
        verify(emitter, times(4)).send(any(SseEmitter.SseEventBuilder.class)); // 3 upstream + saved
    }

    @Test
    void adminPersistsAuthoritativeMapEndOnce() throws Exception {
        upstream(List.of(TOKEN, END_MAP), false);
        AdminMessage saved = new AdminMessage(); saved.setId(99L);
        when(adminPersistence.saveAssistantMessage(any(), eq("question"), eq("complete answer"), eq("[]"), eq("admin_copilot"))).thenReturn(saved);
        runAdmin();
        verify(adminPersistence).saveAssistantMessage(conversation,"question","complete answer","[]","admin_copilot");
        verifyNoMoreInteractions(adminPersistence);
        verify(emitter, times(3)).send(any(SseEmitter.SseEventBuilder.class));
    }

    @Test
    void transportReadFailureAfterEndDoesNotPersist() {
        upstream(List.of(TOKEN, END), true);
        runUser(); runAdmin();
        verifyNoInteractions(userPersistence, adminPersistence, unanswered);
    }

    @Test
    void userDisconnectStillCapturesEndAndSources() throws Exception {
        doThrow(new IOException("disconnect")).when(emitter).send(any(SseEmitter.SseEventBuilder.class));
        upstream(List.of(TOKEN, END, SOURCES), false);
        Message saved = new Message(); saved.setId(99L);
        when(userPersistence.saveAssistantMessage(anyLong(), anyLong(), anyString(), anyString(), anyString(), anyString())).thenReturn(saved);
        runUser();
        verify(userPersistence).saveAssistantMessage(71L,42L,"question","complete answer","[{\"doc_id\":9}]","knowledge_qa");
        verify(emitter).send(any(SseEmitter.SseEventBuilder.class));
    }

    @Test
    void adminDisconnectStillCapturesFinalMap() throws Exception {
        doThrow(new IOException("disconnect")).when(emitter).send(any(SseEmitter.SseEventBuilder.class));
        upstream(List.of(TOKEN, END_MAP), false);
        AdminMessage saved = new AdminMessage(); saved.setId(99L);
        when(adminPersistence.saveAssistantMessage(any(), anyString(), anyString(), anyString(), anyString())).thenReturn(saved);
        runAdmin();
        verify(adminPersistence).saveAssistantMessage(conversation,"question","complete answer","[]","admin_copilot");
        verify(emitter).send(any(SseEmitter.SseEventBuilder.class));
    }

    @Test
    void userPersistenceFailureIsNotRetried() {
        upstream(List.of(TOKEN, END), false);
        when(userPersistence.saveAssistantMessage(anyLong(), anyLong(), anyString(), anyString(), isNull(), anyString())).thenThrow(new IllegalStateException("write failed"));
        runUser();
        verify(userPersistence).saveAssistantMessage(71L,42L,"question","complete answer",null,"unknown");
        verifyNoMoreInteractions(userPersistence);
    }
}
