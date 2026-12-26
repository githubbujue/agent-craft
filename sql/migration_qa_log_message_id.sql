-- Stage 4: optional, exact assistant-message link. Run in the intended AgentCraft schema.
-- Take a backup and arrange a short maintenance window before production DDL.
-- Historical rows remain NULL; no UPDATE/backfill or text-based inference.
-- The nullable unique key permits multiple unlinked logs, but at most one per message.
-- No foreign key/cascade: analytics logs may outlive their deleted conversation.

SET @qa_column_exists = (
    SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'qa_log' AND COLUMN_NAME = 'message_id'
);
SET @qa_ddl = IF(@qa_column_exists = 0,
    'ALTER TABLE qa_log ADD COLUMN message_id BIGINT NULL COMMENT ''Exact assistant message ID, NULL for legacy logs'' AFTER user_id',
    'SELECT ''qa_log.message_id already exists'' AS migration_status');
PREPARE qa_stmt FROM @qa_ddl;
EXECUTE qa_stmt;
DEALLOCATE PREPARE qa_stmt;

SET @qa_unique_exists = (
    SELECT COUNT(*) FROM (
        SELECT INDEX_NAME
        FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'qa_log' AND NON_UNIQUE = 0
        GROUP BY INDEX_NAME
        HAVING COUNT(*) = 1 AND MAX(COLUMN_NAME) = 'message_id'
    ) AS exact_unique_indexes
);
SET @qa_ddl = IF(@qa_unique_exists = 0,
    'ALTER TABLE qa_log ADD UNIQUE KEY uk_qa_log_message_id (message_id)',
    'SELECT ''qa_log.message_id unique index already exists'' AS migration_status');
PREPARE qa_stmt FROM @qa_ddl;
EXECUTE qa_stmt;
DEALLOCATE PREPARE qa_stmt;
