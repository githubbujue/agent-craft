package com.demo.aiknowledge.common;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;
import java.util.regex.Pattern;

/** Startup-only shared JWT signing credential; never log the value/fingerprint. */
public final class JwtSecretSource {
    private static final Pattern SAFE_TEXT = Pattern.compile("[A-Za-z0-9_-]{43,256}");
    private static final String FILE_NAME = ".secrets/jwt-secret.local";
    private JwtSecretSource() {}

    public static String load() {
        return resolve(System.getenv(), Path.of(System.getProperty("user.dir")));
    }

    static String resolve(Map<String, String> environment, Path cwd) {
        if (environment.containsKey("JWT_SECRET")) {
            return validate(environment.get("JWT_SECRET"));
        }
        Path path;
        if (environment.containsKey("JWT_SECRET_FILE")) {
            try {
                path = Path.of(environment.get("JWT_SECRET_FILE"));
                if (!path.isAbsolute()) throw new IllegalStateException("JWT_SECRET_FILE must be an absolute path");
            } catch (RuntimeException ex) {
                throw new IllegalStateException("JWT_SECRET_FILE must be an absolute path");
            }
        } else {
            path = projectFile(cwd);
        }
        try {
            if (!Files.isRegularFile(path) || Files.size(path) > 258) {
                throw new IllegalStateException("JWT secret file missing or invalid; configure the shared secret");
            }
            String value = Files.readString(path, StandardCharsets.UTF_8);
            if (value.endsWith("\r\n")) value = value.substring(0, value.length() - 2);
            else if (value.endsWith("\n")) value = value.substring(0, value.length() - 1);
            return validate(value);
        } catch (IOException | SecurityException ex) {
            throw new IllegalStateException("JWT secret file unavailable; configure the shared secret");
        }
    }

    private static Path projectFile(Path cwd) {
        for (Path p = cwd.toAbsolutePath().normalize(); p != null; p = p.getParent()) {
            if (Files.isRegularFile(p.resolve("pom.xml")) && Files.isRegularFile(p.resolve("python-service/main.py"))) {
                return p.resolve(FILE_NAME);
            }
        }
        throw new IllegalStateException("JWT secret not configured; start from the project directory or set JWT_SECRET_FILE");
    }

    private static String validate(String value) {
        if (value == null || !SAFE_TEXT.matcher(value).matches() || value.chars().distinct().count() < 12) {
            throw new IllegalStateException("JWT secret must be 43-256 URL-safe characters with sufficient variety");
        }
        return value;
    }
}
