-- Stage8 multi-library migration; run only in the intended backed-up schema.
CREATE TABLE IF NOT EXISTS knowledge_base (
 id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
 name VARCHAR(100) NOT NULL, description VARCHAR(1000) NULL,
 visibility VARCHAR(16) NOT NULL, owner_id BIGINT NULL,
 status VARCHAR(16) NOT NULL DEFAULT 'ACTIVE',
 create_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
 update_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
 INDEX idx_kb_visibility_owner (visibility,owner_id,status),
 CONSTRAINT ck_kb_visibility CHECK ((visibility='SHARED' AND owner_id IS NULL) OR (visibility='PERSONAL' AND owner_id IS NOT NULL)),
 CONSTRAINT ck_kb_status CHECK (status IN ('ACTIVE','ARCHIVED'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
INSERT IGNORE INTO knowledge_base(id,name,description,visibility,owner_id,status)
VALUES (1,'Default shared library','Legacy knowledge documents','SHARED',NULL,'ACTIVE');
-- Existing doc IDs and chunks remain unchanged; implicit default backfills legacy rows.
SET @kb_ddl = IF((SELECT COUNT(*) FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='knowledge_doc' AND COLUMN_NAME='kb_id')=0,
 'ALTER TABLE knowledge_doc ADD COLUMN kb_id BIGINT NOT NULL DEFAULT 1', 'SELECT 1');
PREPARE kb_stmt FROM @kb_ddl; EXECUTE kb_stmt; DEALLOCATE PREPARE kb_stmt;
SET @kb_ddl = IF((SELECT COUNT(*) FROM information_schema.STATISTICS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='knowledge_doc' AND INDEX_NAME='idx_knowledge_doc_kb_id')=0,
 'ALTER TABLE knowledge_doc ADD INDEX idx_knowledge_doc_kb_id(kb_id)', 'SELECT 1');
PREPARE kb_stmt FROM @kb_ddl; EXECUTE kb_stmt; DEALLOCATE PREPARE kb_stmt;
SET @kb_ddl = IF((SELECT COUNT(*) FROM information_schema.REFERENTIAL_CONSTRAINTS WHERE CONSTRAINT_SCHEMA=DATABASE() AND TABLE_NAME='knowledge_doc' AND CONSTRAINT_NAME='fk_knowledge_doc_kb')=0,
 'ALTER TABLE knowledge_doc ADD CONSTRAINT fk_knowledge_doc_kb FOREIGN KEY(kb_id) REFERENCES knowledge_base(id)', 'SELECT 1');
PREPARE kb_stmt FROM @kb_ddl; EXECUTE kb_stmt; DEALLOCATE PREPARE kb_stmt;
