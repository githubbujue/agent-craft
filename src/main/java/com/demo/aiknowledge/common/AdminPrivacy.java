package com.demo.aiknowledge.common;

/** Constant, server-owned SQL predicates; no request text is interpolated. */
public final class AdminPrivacy {
    private AdminPrivacy() {}
    public static final String SHARED_LIBRARIES =
        "SELECT id FROM knowledge_base WHERE visibility='SHARED' AND owner_id IS NULL AND status='ACTIVE'";
    public static final String SHARED_DOCUMENTS =
        "SELECT id FROM knowledge_doc WHERE kb_id IN (" + SHARED_LIBRARIES + ")";
    public static final String VISIBLE_RUN = "agent_run.private_context=FALSE AND NOT EXISTS (" +
        "SELECT 1 FROM conversation c WHERE CAST(CAST(c.id AS CHAR) AS BINARY)=CAST(agent_run.conversation_id AS BINARY) " +
        "AND CAST(CAST(c.user_id AS CHAR) AS BINARY)=CAST(agent_run.user_id AS BINARY) AND c.private_context=TRUE)";
    public static final String VISIBLE_RUN_IDS = "SELECT run_id FROM agent_run WHERE " + VISIBLE_RUN;
    public static final String VISIBLE_QA = "qa_log.private_context=FALSE AND NOT EXISTS (" +
        "SELECT 1 FROM message m JOIN conversation c ON c.id=m.conversation_id " +
        "WHERE m.id=qa_log.message_id AND c.user_id=qa_log.user_id AND c.private_context=TRUE)";
}
