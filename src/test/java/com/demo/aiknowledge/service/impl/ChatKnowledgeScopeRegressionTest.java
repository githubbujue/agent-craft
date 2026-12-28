package com.demo.aiknowledge.service.impl;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.conditions.Wrapper;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.demo.aiknowledge.dto.AiResponse;
import com.demo.aiknowledge.controller.ChatController;
import com.demo.aiknowledge.entity.*;
import com.demo.aiknowledge.exception.GlobalExceptionHandler;
import com.demo.aiknowledge.exception.KnowledgeUploadException;
import com.demo.aiknowledge.mapper.*;
import com.demo.aiknowledge.service.*;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.*;
import org.springframework.core.task.TaskExecutor;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.web.client.RestTemplate;

import java.util.List;
import java.util.function.Function;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

class ChatKnowledgeScopeRegressionTest {
    private final ConversationMapper conversations = mock(ConversationMapper.class);
    private final MessageMapper messages = mock(MessageMapper.class);
    private final KnowledgeBaseMapper libraries = mock(KnowledgeBaseMapper.class);
    private final KnowledgeBaseService scope = new KnowledgeBaseService(libraries);
    private final AiService ai = mock(AiService.class);
    private final ChatPersistenceService persistence = mock(ChatPersistenceService.class);
    private final ConversationLifecycle lifecycle = mock(ConversationLifecycle.class);
    private final ConversationContextService contexts = mock(ConversationContextService.class);
    private final QaUnansweredService unanswered = mock(QaUnansweredService.class);
    private final TaskExecutor executor = mock(TaskExecutor.class);
    private final Conversation conversation = new Conversation();
    private final ObjectMapper mapper = new ObjectMapper();

    @BeforeAll static void metadata() {
        TableInfoHelper.initTableInfo(new MapperBuilderAssistant(new MybatisConfiguration(), ""), Conversation.class);
    }
    private static KnowledgeBase lib(long id, String visibility, Long owner) {
        KnowledgeBase b = new KnowledgeBase(); b.setId(id); b.setVisibility(visibility); b.setOwnerId(owner);
        b.setStatus("ACTIVE"); return b;
    }
    @BeforeEach void setup() {
        conversation.setId(71L); conversation.setUserId(42L); conversation.setPrivateContext(false);
        when(conversations.selectById(71L)).thenReturn(conversation);
        when(libraries.selectById(1L)).thenReturn(lib(1L, "SHARED", null));
        when(libraries.selectById(7L)).thenReturn(lib(7L, "PERSONAL", 42L));
        when(libraries.selectById(8L)).thenReturn(lib(8L, "PERSONAL", 99L));
        SecurityContextHolder.getContext().setAuthentication(new UsernamePasswordAuthenticationToken(
                "42", "", List.of(new SimpleGrantedAuthority("ROLE_USER"))));
    }
    @AfterEach void reset() { SecurityContextHolder.clearContext(); }
    private ChatServiceImpl sync() {
        return new ChatServiceImpl(conversations,messages,mock(QaLogMapper.class),ai,unanswered,contexts,
                mapper,mock(CacheService.class),persistence,mock(ConversationContextMapper.class),lifecycle,scope);
    }
    private ChatStreamServiceImpl stream() {
        return new ChatStreamServiceImpl(conversations,messages,persistence,contexts,lifecycle,ai,unanswered,mapper,executor,scope);
    }
    @Test void otherOwnersPersonalKbRejectedAtUserEntryBeforeSavingOrProvider() throws Exception {
        MockMvc mvc=MockMvcBuilders.standaloneSetup(new ChatController(sync(),stream()))
                .setControllerAdvice(new GlobalExceptionHandler()).build();
        String req="{\"conversationId\":71,\"userId\":99,\"content\":\"synthetic\",\"kbMode\":\"manual\",\"kbIds\":[8]}";
        mvc.perform(post("/api/chat/messages").contentType("application/json").content(req))
                .andExpect(status().isForbidden());
        mvc.perform(post("/api/chat/stream").contentType("application/json").content(req))
                .andExpect(status().isForbidden());
        verifyNoInteractions(persistence,contexts,ai,executor);
    }
    @Test void autoAndExplicitIdsContradictionRejectedBeforeAnyProvider() {
        assertThrows(KnowledgeUploadException.class,()->stream().streamAnswer(42L,71L,"synthetic",List.of(1L),"auto"));
        assertThrows(KnowledgeUploadException.class,()->sync().sendMessage(42L,71L,"synthetic",List.of(),"manual"));
        verifyNoInteractions(persistence, contexts, ai, executor);
    }
    @Test void adminWithSameNumericIdCannotSelectOrdinaryPersonalKb() {
        AdminConversation ac=new AdminConversation(); ac.setId(71L); ac.setAdminId(42L);
        AdminConversationMapper adminRows=mock(AdminConversationMapper.class);
        when(adminRows.selectById(71L)).thenReturn(ac);
        AdminChatPersistenceService adminPersistence=mock(AdminChatPersistenceService.class);
        AdminChatServiceImpl svc=new AdminChatServiceImpl(adminRows,mock(AdminMessageMapper.class),
                mock(RestTemplate.class),mapper,ai,adminPersistence,executor,scope);
        assertThrows(KnowledgeUploadException.class,()->svc.streamAnswer(42L,71L,"synthetic",List.of(7L),"manual"));
        verifyNoInteractions(adminPersistence, ai, executor);
    }
    @Test void privateOwnerMarksConversationAndEarlierTelemetryBeforeProvider() {
        when(lifecycle.whileActive(eq(71L),eq(42L),eq(false),any())).thenAnswer(inv -> {
            Function<Conversation,Boolean> action=inv.getArgument(3); return action.apply(conversation);
        });
        when(contexts.buildPromptContext(71L,42L,"synthetic")).thenReturn("");
        when(lifecycle.isActive(71L,42L)).thenReturn(true);
        AiResponse response=new AiResponse(); response.setAnswer("抱歉，无法回答");
        when(ai.ask("synthetic","",42L,71L,List.of(7L),"manual",true)).thenReturn(response);
        Message saved=new Message();saved.setId(99L);saved.setPrivateContext(true);
        when(persistence.saveAssistantMessage(eq(71L),eq(42L),eq("synthetic"),anyString(),isNull(),isNull())).thenReturn(saved);
        assertSame(saved,sync().sendMessage(42L,71L,"synthetic",List.of(7L),"manual"));
        org.mockito.InOrder order=inOrder(conversations,persistence,ai);
        order.verify(conversations).update(isNull(),any(Wrapper.class));
        order.verify(conversations).markExistingQaPrivate(71L,42L);
        order.verify(conversations).markExistingRunsPrivate("71","42");
        order.verify(persistence).saveUserMessage(71L,42L,"synthetic");
        order.verify(ai).ask("synthetic","",42L,71L,List.of(7L),"manual",true);
        verifyNoInteractions(unanswered);
    }
    @Test void subsequentSharedScopeRemainsPrivateAndSuppressesUnansweredRawQuestion() {
        conversation.setPrivateContext(true);
        when(contexts.buildPromptContext(71L,42L,"synthetic")).thenReturn("");
        when(lifecycle.isActive(71L,42L)).thenReturn(true);
        AiResponse response=new AiResponse(); response.setAnswer("抱歉，无法回答");
        when(ai.ask("synthetic","",42L,71L,List.of(1L),null,true)).thenReturn(response);
        Message saved=new Message();saved.setId(99L);saved.setPrivateContext(true);
        when(persistence.saveAssistantMessage(eq(71L),eq(42L),eq("synthetic"),anyString(),isNull(),isNull())).thenReturn(saved);
        assertSame(saved,sync().sendMessage(42L,71L,"synthetic"));
        verify(ai).ask("synthetic","",42L,71L,List.of(1L),null,true);
        verifyNoInteractions(unanswered);
    }
    @Test void assistantQaLogInheritsLockedConversationFlag() {
        conversation.setPrivateContext(true);
        when(lifecycle.requireOwnedForUpdate(71L,42L)).thenReturn(conversation);
        when(messages.insert(any(Message.class))).thenAnswer(i->{Message msg=i.getArgument(0);msg.setId(99L);return 1;});
        QaLogMapper logs=mock(QaLogMapper.class); when(logs.insert(any(QaLog.class))).thenReturn(1);
        Message result = new ChatPersistenceServiceImpl(messages,logs,contexts,lifecycle)
                .saveAssistantMessage(71L,42L,"synthetic","answer",null,"knowledge_qa");
        assertTrue(result.getPrivateContext());
        verify(logs).insert(argThat(log -> Boolean.TRUE.equals(log.getPrivateContext()) && log.getMessageId()==99L));
    }
}
