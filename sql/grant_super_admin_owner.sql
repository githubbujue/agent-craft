-- Explicit one-account grant, not part of migration/init/startup.
-- Requires a verified intended database and separately authorized owner grant.
-- In the SAME mysql session set these variables first:
--   SET @governance_owner_admin_id = <verified exact admin PK>;
--   SET @governance_expected_schema = '<verified schema>';
--   SET @governance_confirm_owner_grant = 'GRANT_EXACT_ADMIN';
-- Then SOURCE this script. Never set these variables from an untrusted request.
START TRANSACTION;
-- Lock the unique existing username row; select only its numeric ID (no credentials).
SELECT id AS verified_admin_id FROM `admin` WHERE BINARY username=BINARY 'admin' FOR UPDATE;
SET @gov_owner_match = (SELECT COUNT(*) FROM `admin` WHERE BINARY username=BINARY 'admin');
SET @gov_id_match = (SELECT COUNT(*) FROM `admin` WHERE BINARY username=BINARY 'admin' AND id=@governance_owner_admin_id);
SET @gov_grant_ok = IF(@governance_confirm_owner_grant='GRANT_EXACT_ADMIN' AND @governance_expected_schema=DATABASE() AND @governance_owner_admin_id IS NOT NULL
 AND CAST(@governance_owner_admin_id AS CHAR) REGEXP '^[1-9][0-9]*$' AND @governance_owner_admin_id>0 AND @gov_owner_match=1 AND @gov_id_match=1,1,0);
-- No other accounts are changed. Failed guards produce an explicit negative result.
UPDATE `admin` SET is_super_admin=TRUE
 WHERE @gov_grant_ok=1 AND id=@governance_owner_admin_id AND BINARY username=BINARY 'admin';
SET @gov_grant_verified = IF(@gov_grant_ok=1 AND (SELECT COUNT(*) FROM `admin`
 WHERE id=@governance_owner_admin_id AND BINARY username=BINARY 'admin' AND is_super_admin=TRUE)=1,1,0);
COMMIT;
SELECT @gov_grant_verified AS owner_grant_verified;
-- Reset confirmation variables so rerunning requires explicit authorization again.
SET @governance_owner_admin_id = NULL;
SET @governance_confirm_owner_grant = NULL;

SET @governance_expected_schema = NULL;
