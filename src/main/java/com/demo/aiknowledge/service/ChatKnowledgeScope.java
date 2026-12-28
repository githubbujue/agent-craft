package com.demo.aiknowledge.service;

import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.demo.aiknowledge.common.ErrorCode;
import com.demo.aiknowledge.entity.Conversation;
import com.demo.aiknowledge.exception.BusinessException;
import com.demo.aiknowledge.mapper.ConversationMapper;

public final class ChatKnowledgeScope {
    private ChatKnowledgeScope() {}
    public static java.util.List<Long> select(KnowledgeBaseService service, java.util.List<Long> ids,
                                              String mode, Long actorId, boolean admin) {
        if ("auto".equals(mode)) {
            if (ids != null && !ids.isEmpty()) throw invalidMode();
            return service.authorizeAutoRead(actorId, admin);
        }
        if (mode != null && !"manual".equals(mode)) throw invalidMode();
        if ("manual".equals(mode) && (ids == null || ids.isEmpty())) throw invalidMode();
        return service.authorizeRead(ids, actorId, admin);
    }
    private static com.demo.aiknowledge.exception.KnowledgeUploadException invalidMode() {
        return new com.demo.aiknowledge.exception.KnowledgeUploadException(
                org.springframework.http.HttpStatus.BAD_REQUEST, "Invalid knowledge selection");
    }
    public static boolean markPrivate(ConversationMapper mapper, ConversationLifecycle lifecycle,
                                      Conversation conversation, Long userId, boolean selectedPersonal) {
        if (!selectedPersonal) {
            return Boolean.TRUE.equals(conversation.getPrivateContext());
        }
        // Mark the current conversation plus already persisted reporting records in one
        // row-locked transaction, before any user message, memory or provider activity.
        Boolean result = lifecycle.whileActive(conversation.getId(), userId, Boolean.FALSE, locked -> {
            if (!Boolean.TRUE.equals(locked.getPrivateContext())) {
                mapper.update(null, new LambdaUpdateWrapper<Conversation>()
                        .eq(Conversation::getId, locked.getId())
                        .eq(Conversation::getUserId, userId)
                        .set(Conversation::getPrivateContext, true));
                mapper.markExistingQaPrivate(locked.getId(), userId);
                mapper.markExistingRunsPrivate(String.valueOf(locked.getId()), String.valueOf(userId));
            }
            return Boolean.TRUE;
        });
        if (!Boolean.TRUE.equals(result)) throw new BusinessException(ErrorCode.FORBIDDEN);
        return true;
    }
}
