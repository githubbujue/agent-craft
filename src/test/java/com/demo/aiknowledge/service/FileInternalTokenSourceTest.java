package com.demo.aiknowledge.service;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.attribute.FileTime;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * 密钥文件型 token 来源的行为约束。
 *
 * <p>这套用例要锁住的核心是"任何启动方式都能拿到同一个值"：
 * 文件缺失时自建、已存在时复用、被改后跟随、取不到时安静返回空串。
 */
class FileInternalTokenSourceTest {

    @TempDir
    Path tempDir;

    private Path tokenFile() {
        return tempDir.resolve("secrets").resolve("internal-token");
    }

    private FileInternalTokenSource source(String explicitToken) {
        return new FileInternalTokenSource(tokenFile().toString(), explicitToken);
    }

    @Test
    @DisplayName("文件缺失时自动生成并落盘，长度 32 字符")
    void generatesWhenMissing() throws IOException {
        String token = source("").token();

        assertEquals(32, token.length());
        assertTrue(Files.isRegularFile(tokenFile()));
        assertEquals(token, Files.readString(tokenFile(), StandardCharsets.UTF_8).trim());
    }

    @Test
    @DisplayName("新的实例读同一文件得到同一 token，不会重新生成")
    void reusesExistingFile() throws IOException {
        String first = source("").token();

        String second = source("").token();

        assertEquals(first, second);
    }

    @Test
    @DisplayName("空文件视为无效并重新生成")
    void regeneratesWhenFileBlank() throws IOException {
        Files.createDirectories(tokenFile().getParent());
        Files.writeString(tokenFile(), "   \n", StandardCharsets.UTF_8);

        String token = source("").token();

        assertEquals(32, token.length());
        assertEquals(token, Files.readString(tokenFile(), StandardCharsets.UTF_8).trim());
    }

    @Test
    @DisplayName("显式配置的环境变量优先，且不落盘")
    void explicitTokenWins() {
        String token = source("env-token").token();

        assertEquals("env-token", token);
        assertFalse(Files.exists(tokenFile()), "显式配置时不应生成文件");
    }

    @Test
    @DisplayName("文件被改写后按 mtime 重读，不会一直用旧值")
    void reloadsAfterFileChanged() throws IOException {
        FileInternalTokenSource source = source("");
        String first = source.token();

        Files.writeString(tokenFile(), "rotated-token-value", StandardCharsets.UTF_8);
        // 强制刷新 mtime：同毫秒内写入时 mtime 可能不变，真实场景不会这么极端
        Files.setLastModifiedTime(tokenFile(),
                FileTime.fromMillis(Files.getLastModifiedTime(tokenFile()).toMillis() + 2000));

        assertNotEquals(first, source.token());
        assertEquals("rotated-token-value", source.token());
    }

    @Test
    @DisplayName("无法落盘时返回空串，不抛异常")
    void returnsEmptyWhenUnwritable() throws IOException {
        // 把目标路径建成目录：isRegularFile 为 false，后续 rename 到它失败
        Files.createDirectories(tokenFile());

        assertEquals("", source("").token());
    }

    @Test
    void rotationWithUnchangedMtime() throws IOException {
        FileInternalTokenSource source = source("");
        source.token();
        FileTime originalTime = Files.getLastModifiedTime(tokenFile());
        Files.writeString(tokenFile(), "same-time-rotated", StandardCharsets.UTF_8);
        Files.setLastModifiedTime(tokenFile(), originalTime);
        assertEquals("same-time-rotated", source.token());
    }

    @Test
    void twoSourcesCreateOneToken() throws Exception {
        java.util.concurrent.ExecutorService executor = java.util.concurrent.Executors.newFixedThreadPool(2);
        try {
            FileInternalTokenSource first = source("");
            FileInternalTokenSource second = source("");
            var a = executor.submit(first::token);
            var b = executor.submit(second::token);
            String actual = a.get(5, java.util.concurrent.TimeUnit.SECONDS);
            assertFalse(actual.isBlank());
            assertEquals(actual, b.get(5, java.util.concurrent.TimeUnit.SECONDS));
            assertEquals(actual, Files.readString(tokenFile(), StandardCharsets.UTF_8).trim());
        } finally {
            executor.shutdownNow();
        }
    }
}
