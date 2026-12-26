package com.demo.aiknowledge.service.impl;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.List;
import java.util.Map;

/** An upstream stream is successful only after a single nonempty end and clean EOF.
 * The current QA protocol permits sources immediately after end. */
final class SseAnswerCompletion {
    private final ObjectMapper mapper;
    private String taskType;
    private String sourcesJson;
    private String answer;
    private boolean ended;
    private boolean failed;
    private boolean trailingSources;
    private boolean upstreamError;

    SseAnswerCompletion(ObjectMapper mapper, String defaultTaskType) {
        this.mapper = mapper;
        this.taskType = defaultTaskType;
    }

    /** Returns whether this event is safe to forward. A failure is irreversible. */
    boolean accept(Map<String, Object> event) {
        if (failed) return false;
        if (event == null || !(event.get("type") instanceof String type) || type.isBlank()) {
            return invalidate();
        }
        if ("error".equals(type)) {
            failed = true;
            upstreamError = true;
            return true; // preserve the original upstream error for the client
        }
        if ("saved".equals(type)) return invalidate(); // only Java may acknowledge persistence
        if (ended && (!"sources".equals(type) || trailingSources)) return invalidate();

        switch (type) {
            case "token":
                if (!(event.get("content") instanceof String)) return invalidate();
                break;
            case "end":
                Object content = event.get("content");
                Object finalAnswer = content;
                if (content instanceof Map<?, ?> map) {
                    if (Boolean.TRUE.equals(map.get("error"))) return invalidate();
                    finalAnswer = map.get("answer");
                    if (!setSources(map.get("sources"))) return invalidate();
                    setTaskType(map.get("task_type"));
                }
                if (!(finalAnswer instanceof String text) || text.isBlank()) return invalidate();
                answer = text;
                ended = true;
                break;
            case "sources":
                if (!setSources(event.get("sources"))) return invalidate();
                setTaskType(event.get("task_type"));
                if (ended) trailingSources = true;
                break;
            case "routed":
                setTaskType(event.get("task_type"));
                break;
            default:
                // Nonterminal upstream progress events retain their existing protocol.
                break;
        }
        return true;
    }

    private boolean setSources(Object value) {
        if (value == null) return true;
        if (!(value instanceof List<?>)) return false;
        try {
            sourcesJson = mapper.writeValueAsString(value);
            return true;
        } catch (Exception ignored) {
            return false;
        }
    }

    private void setTaskType(Object type) {
        if (type instanceof String text && !text.isBlank()) taskType = text;
    }

    private boolean invalidate() {
        failed = true;
        return false;
    }

    boolean isComplete() { return ended && !failed; }
    boolean hasUpstreamError() { return upstreamError; }
    String answer() { return answer; }
    String sourcesJson() { return sourcesJson; }
    String taskType() { return taskType; }
}
