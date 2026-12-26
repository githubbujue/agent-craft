package com.demo.aiknowledge.common;

import com.demo.aiknowledge.exception.BusinessException;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.regex.Pattern;

/** Shared UTF-8 length rules; never truncate a BCrypt credential. */
public final class PasswordPolicy {
    private static final BCryptPasswordEncoder ENCODER = new BCryptPasswordEncoder();
    private static final Pattern BCRYPT = Pattern.compile("^\\$2[aby]\\$\\d{2}\\$[./A-Za-z0-9]{53}$");
    private PasswordPolicy() {}

    public static boolean isHash(String stored) {
        return stored != null && BCRYPT.matcher(stored).matches();
    }

    public static boolean validCurrent(String value) {
        return value != null && !value.isEmpty() && utf8Length(value) <= 1024;
    }

    public static int utf8Length(String value) {
        return value.getBytes(StandardCharsets.UTF_8).length;
    }

    public static boolean matches(String supplied, String stored) {
        if (!validCurrent(supplied) || stored == null) return false;
        if (isHash(stored)) {
            if (utf8Length(supplied) > 72) return false;
            try {
                return ENCODER.matches(supplied, stored);
            } catch (IllegalArgumentException malformed) {
                return false;
            }
        }
        // Do not accept malformed hash-looking data as a plaintext login.
        if (stored.startsWith("$2")) return false;
        return MessageDigest.isEqual(supplied.getBytes(StandardCharsets.UTF_8),
                stored.getBytes(StandardCharsets.UTF_8));
    }

    public static void requireNew(String value) {
        requireLength(value, 8);
    }

    public static void requireRegistration(String value) {
        // Preserve the original six-character registration minimum.
        requireLength(value, 6);
    }

    private static void requireLength(String value, int minimum) {
        if (value == null || value.isBlank() || value.codePointCount(0, value.length()) < minimum
                || utf8Length(value) > 72) {
            throw new BusinessException(ErrorCode.INVALID_PARAMS,
                    "密码至少 " + minimum + " 个字符且 UTF-8 编码不得超过 72 字节");
        }
    }

    public static String hash(String value) {
        if (!validCurrent(value) || utf8Length(value) > 72) {
            throw new BusinessException(ErrorCode.INVALID_PARAMS, "密码长度不符合要求");
        }
        return ENCODER.encode(value);
    }

    /** An already-existing, unusually long plaintext password remains usable for change,
     * but must not be silently truncated by a login-time BCrypt migration. */
    public static boolean shouldMigrate(String supplied, String stored) {
        return !isHash(stored) && validCurrent(supplied) && utf8Length(supplied) <= 72;
    }
}
