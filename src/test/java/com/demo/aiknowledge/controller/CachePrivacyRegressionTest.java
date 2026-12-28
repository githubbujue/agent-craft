package com.demo.aiknowledge.controller;

import com.demo.aiknowledge.service.CacheService;
import com.demo.aiknowledge.exception.BusinessException;
import org.junit.jupiter.api.Test;
import java.util.Map;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;
class CachePrivacyRegressionTest {
    @Test void operatorCannotInspectOrMutateArbitraryPrivateConversationKeys() {
        CacheService cache = mock(CacheService.class);
        CacheController api = new CacheController(cache);
        assertThrows(BusinessException.class, () -> api.getCacheValue("conversation_context", "42"));
        assertThrows(BusinessException.class, () -> api.deleteCacheKey("conversation_context", "42"));
        assertThrows(BusinessException.class, () -> api.batchOperation(Map.of("operation", "exists", "cacheName", "conversation_context", "keys", java.util.List.of("42"))));
        assertThrows(BusinessException.class, () -> api.clearCache("*"));
        verifyNoInteractions(cache);
    }
    @Test void knownCacheInfoOnlyIncludesAggregateStats() {
        CacheService cache = mock(CacheService.class);
        when(cache.getStats("conversation_context")).thenReturn(new java.util.HashMap<>());
        Map<String,Object> result = new CacheController(cache).getCacheInfo("conversation_context");
        assertFalse(result.containsKey("keys"));
        assertFalse(result.containsKey("value"));
        verify(cache, never()).keys(anyString(),anyString());
    }
}
