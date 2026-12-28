-- Super-admin governance: additive only; back up and verify the intended schema first.
-- Existing accounts are NOT granted super-admin; explicit owner grant is separate.
SET @gov_ddl = IF((SELECT COUNT(*) FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='admin' AND COLUMN_NAME='is_super_admin')=0,
 'ALTER TABLE `admin` ADD COLUMN `is_super_admin` BOOLEAN NOT NULL DEFAULT FALSE', 'SELECT 1');
PREPARE gov_stmt FROM @gov_ddl; EXECUTE gov_stmt; DEALLOCATE PREPARE gov_stmt;

SET @gov_ddl = IF((SELECT COUNT(*) FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='knowledge_doc' AND COLUMN_NAME='archived_from_status')=0,
 'ALTER TABLE `knowledge_doc` ADD COLUMN `archived_from_status` VARCHAR(20) NULL', 'SELECT 1');
PREPARE gov_stmt FROM @gov_ddl; EXECUTE gov_stmt; DEALLOCATE PREPARE gov_stmt;

-- No foreign keys: audit survives target deletion. App offers INSERT/SELECT only.
-- Database administrators can still alter data; this is application-level append-only.
CREATE TABLE IF NOT EXISTS governance_audit (
 id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
 request_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 actor_admin_id BIGINT NOT NULL,
 action VARCHAR(32) NOT NULL,
 target_owner_id BIGINT NULL,
 target_kb_id BIGINT NULL,
 target_doc_id BIGINT NULL,
 phase VARCHAR(12) NOT NULL,
 outcome VARCHAR(12) NOT NULL,
 reason_code VARCHAR(32) NOT NULL,
 result_code VARCHAR(40) NOT NULL,
 created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
 UNIQUE KEY uk_governance_request_phase(request_id,phase),
 INDEX idx_governance_created(created_at,id),
 INDEX idx_governance_actor(actor_admin_id,created_at,id),
 INDEX idx_governance_target_owner(target_owner_id,created_at,id),
 INDEX idx_governance_target_kb(target_kb_id,created_at,id),
 INDEX idx_governance_target_doc(target_doc_id,created_at,id),
 CONSTRAINT ck_governance_action CHECK (action IN ('LIST_LIBRARIES','LIST_DOCUMENTS','AUDIT_LIST','PREVIEW','DOWNLOAD','RENAME','ARCHIVE','RESTORE','DELETE')),
 CONSTRAINT ck_governance_reason CHECK (reason_code IN ('GOVERNANCE_REVIEW','OWNER_REQUEST','SUPPORT_REQUEST','SECURITY_REVIEW','CONTENT_GOVERNANCE','LEGAL_COMPLIANCE')),
 CONSTRAINT ck_governance_phase_outcome CHECK ((phase='ATTEMPT' AND outcome='STARTED' AND result_code='STARTED') OR
   (phase='RESULT' AND outcome IN ('SUCCESS','FAILED','DENIED') AND result_code<>'STARTED'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
