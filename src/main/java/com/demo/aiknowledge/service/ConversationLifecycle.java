package com.demo.aiknowledge.service;

import com.demo.aiknowledge.common.ErrorCode;
import com.demo.aiknowledge.config.CacheConfig;
import com.demo.aiknowledge.entity.Conversation;
import com.demo.aiknowledge.exception.BusinessException;
import com.demo.aiknowledge.mapper.ConversationMapper;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Component;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;
import org.springframework.transaction.support.TransactionTemplate;

import java.util.List;
import java.util.Objects;
import java.util.function.Function;

/**
 * The authoritative conversation row is the lifecycle lock. All short writes
 * and memory cache accesses share it with deletion; never hold it over an LLM
 * call. Python uses the same row lock for Redis history so a late stream cannot
 * recreate a deleted conversation even if post-commit cache deletion fails.
 */
@Component
@RequiredArgsConstructor
@Slf4j
public class ConversationLifecycle {
    private final ConversationMapper conversationMapper;
    private final PlatformTransactionManager transactionManager;
    private final CacheService cacheService;
    private final StringRedisTemplate stringRedisTemplate;

    @Transactional(propagation = Propagation.MANDATORY)
    public Conversation requireOwnedForUpdate(Long id, Long owner) {
        Conversation row = conversationMapper.lockById(id);
        if (row == null) {
            throw new BusinessException(ErrorCode.INVALID_PARAMS, "会话不存在");
        }
        if (owner == null || !Objects.equals(owner, row.getUserId())) {
            throw new BusinessException(ErrorCode.FORBIDDEN);
        }
        return row;
    }

    /** Null owner is allowed only for internally triggered work keyed by an existing row. */
    public <T> T whileActive(Long id, Long owner, T missing, Function<Conversation, T> action) {
        if (id == null) {
            return missing;
        }
        return new TransactionTemplate(transactionManager).execute(status -> {
            Conversation row = conversationMapper.lockById(id);
            if (row == null || (owner != null && !Objects.equals(owner, row.getUserId()))) {
                return missing;
            }
            return action.apply(row);
        });
    }

    public boolean isActive(Long id, Long owner) {
        if (id == null) {
            return false;
        }
        Conversation row = conversationMapper.selectById(id);
        return row != null && (owner == null || Objects.equals(owner, row.getUserId()));
    }

    /** Private-library history must not spill into other conversations or shared QA logs. */
    public boolean isSharedRecallActive(Long id, Long owner) {
        if (id == null || owner == null) return false;
        Conversation row = conversationMapper.selectById(id);
        return row != null && Objects.equals(owner, row.getUserId())
                && !Boolean.TRUE.equals(row.getPrivateContext());
    }

    public void clearAfterCommit(Long id) {
        if (!TransactionSynchronizationManager.isSynchronizationActive()) {
            throw new IllegalStateException("Conversation deletion must be transactional");
        }
        TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
            @Override
            public void afterCommit() {
                String key = String.valueOf(id);
                try {
                    // @Primary CacheService also invalidates Caffeine's local entry.
                    cacheService.delete(CacheConfig.CacheConstants.CACHE_CONVERSATION_CONTEXT, key);
                    cacheService.delete(CacheConfig.CacheConstants.CACHE_CONVERSATION_CONTEXT,
                            CacheConfig.CacheConstants.KEY_CONVERSATION_CONTEXT + key);
                } catch (Exception e) {
                    log.warn("Conversation cache invalidation failed after commit: id={}", id, e);
                }
                try {
                    // Exact keys only, including historical cache formats; no user-wide deletion.
                    stringRedisTemplate.delete(List.of(
                            "conv:ctx:" + key, "conv:ctx:conv:ctx:" + key,
                            "conv:summary:" + key, "conversation:" + key + ":messages",
                            "conversation:" + key + ":summary"));
                } catch (Exception e) {
                    // DB deletion is already committed. Readers/writers check the DB
                    // row before using caches, so stale keys cannot resurrect memory.
                    log.warn("Conversation Redis cleanup failed after commit: id={}", id, e);
                }
            }
        });
    }
}
