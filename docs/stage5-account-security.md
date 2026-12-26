# Stage 5 – Account settings and credential lifecycle

## Account flows

- Admin: **账号设置 → 修改密码**, POST /api/admin/password, accepts currentPassword and newPassword. The authenticated ADMIN JWT and its principal identify the account. No caller-supplied administrator ID is trusted.
- Ordinary user: **账号设置**, POST /api/auth/update. Username-only updates are permitted for the authenticated USER. Optional legacy userId must match the JWT principal. Password updates require currentPassword and password (new password). An administrator token cannot modify an ordinary account through this endpoint.
- Frontend confirms the new password, requires at least 8 Unicode code points and no more than 72 UTF-8 bytes. Backend enforces the same limits; registration retains its existing minimum of 6 characters while enforcing the BCrypt byte cap.
- Login verifies BCrypt hashes. A valid legacy plaintext password is lazily migrated in the same row-locked transaction; a plaintext password beyond the BCrypt byte limit is never silently truncated and can still be changed using the existing password. Wrong passwords do not migrate. Password changes lock the actual account row, recheck the authenticated credential stamp and current password, then write only a new BCrypt hash. Same-password changes are refused.

## Credentials and session invalidation

- JWTs use an explicit access or refresh tokenType, a role-specific positive userId, and a matching subject. User and administrator IDs are independent namespaces.
- A domain-separated HMAC-SHA256 credentialStamp is calculated from the current stored credential using the server JWT secret, role and ID. The token carries neither plaintext nor the stored BCrypt hash. The Java security filter and Python memory routes independently validate it against the current account. A successful change or legacy migration invalidates prior access and refresh tokens immediately on the next authorization check.
- /api/auth/refresh accepts only a current USER refresh JWT; an ADMIN token or access token cannot mint a new user session. Invalid or stale access credentials return 401, whereas a valid identity with inadequate role permissions remains forbidden.
- Credential-bearing persistence mappers do not log parameter/result values. Account entities and credential DTOs redact passwords in string representations; entity JSON never emits the password.
- Java↔Python internal-token authentication is unchanged. Existing exact localhost/127.0.0.1 frontend CORS fix is retained; no wildcard credentialed origins are permitted.

## Rollout

No schema migration is required; the existing password columns hold BCrypt hashes. Deploy the Java and Python versions together, since their access-token format must agree, then refresh the frontend. Existing tokens from the older release do not contain the new claims and will be rejected; users sign in again with their existing passwords. The new password is never generated or changed during deployment itself. Keep the configured JWT signing secret identical in Java and Python; use a strong private secret and coordinate any rotation separately. Do not activate auto schema upgrades for this change.

## Verification

The isolated regression uses synthetic admin/user accounts (including overlapping numeric IDs), real MySQL/Redis, Java HTTP, Python memory router, and a Vite proxy. Verify legacy migration only on successful login, wrong current password, missing/malformed token, supplied foreign ID, cross-role refresh, simultaneous password updates, old token invalidation on both services, new login, intact other-role/other-account state, and absence of test plaintext/password hashes/JWTs from service logs. The production instance and its existing credentials are not used in these tests.
