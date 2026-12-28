-- Stage 8 privacy provenance. Run after migration_knowledge_base.sql in the intended schema.
-- Historical content was created before personal libraries existed, hence FALSE default.
-- Flags remain TRUE permanently once personally scoped content enters a conversation/run/log.
-- Additive only. Take an application-consistent backup before formal DDL.
-- Never roll back to an older binary after private-library content exists: it ignores these guards.

SET @kb_priv_exists = (SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'conversation' AND COLUMN_NAME = 'private_context');
SET @kb_priv_ddl = IF(@kb_priv_exists = 0,
    'ALTER TABLE `conversation` ADD COLUMN `private_context` BOOLEAN NOT NULL DEFAULT FALSE',
    'SELECT ''conversation.private_context already exists'' AS migration_status');
PREPARE kb_priv_stmt FROM @kb_priv_ddl;
EXECUTE kb_priv_stmt;
DEALLOCATE PREPARE kb_priv_stmt;

SET @kb_priv_exists = (SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'qa_log' AND COLUMN_NAME = 'private_context');
SET @kb_priv_ddl = IF(@kb_priv_exists = 0,
    'ALTER TABLE `qa_log` ADD COLUMN `private_context` BOOLEAN NOT NULL DEFAULT FALSE',
    'SELECT ''qa_log.private_context already exists'' AS migration_status');
PREPARE kb_priv_stmt FROM @kb_priv_ddl;
EXECUTE kb_priv_stmt;
DEALLOCATE PREPARE kb_priv_stmt;

SET @kb_priv_exists = (SELECT COUNT(*) FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'agent_run' AND COLUMN_NAME = 'private_context');
SET @kb_priv_ddl = IF(@kb_priv_exists = 0,
    'ALTER TABLE `agent_run` ADD COLUMN `private_context` BOOLEAN NOT NULL DEFAULT FALSE',
    'SELECT ''agent_run.private_context already exists'' AS migration_status');
PREPARE kb_priv_stmt FROM @kb_priv_ddl;
EXECUTE kb_priv_stmt;
DEALLOCATE PREPARE kb_priv_stmt;
