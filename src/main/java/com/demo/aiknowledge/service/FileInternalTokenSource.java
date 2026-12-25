package com.demo.aiknowledge.service;

import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.channels.FileChannel;
import java.nio.channels.FileLock;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.StandardCopyOption;
import java.nio.file.StandardOpenOption;
import java.nio.file.attribute.PosixFilePermissions;
import java.security.SecureRandom;
import java.util.Base64;

/**
 * 从密钥文件读取内部调用 token，缺失时自动生成。
 *
 * <p>为什么不用环境变量（之前就是环境变量）：
 * `INTERNAL_TOKEN` 被抄在 `start-all.ps1` 与 `.env` 两处，改一处忘另一处的症状是
 * "摘要静默降级 / 向量召回不命中"，没有任何报错指向配置。文件只有一份、
 * 且任何启动方式（脚本、手动 uvicorn、直接 java -jar）都能读到，才谈得上"必定一致"。
 *
 * <p>职责划分：<b>只有 Java 生成，Python 只读</b>。双方都能写就会在并发启动时
 * 各自生成一个值，反而制造不一致；双方每次直接读小文件，原子替换后不受时间戳精度影响。
 *
 * <p>优先级：显式 {@code internal.token}（即环境变量 INTERNAL_TOKEN） &gt; 密钥文件 &gt; 空。
 * 保留 env 优先是为了容器部署（只读根文件系统、密钥由 K8s Secret 注入），
 * 代价是"两处都能配"，所以显式配置时打一条 WARN 明确告知文件被忽略。
 */
@Component
@Slf4j
public class FileInternalTokenSource implements InternalTokenSource {

    /** 24 字节随机数的 base64url 无填充形式，32 个字符 */
    private static final int TOKEN_BYTES = 24;

    private final Path tokenFile;
    private final String explicitToken;

    // 单 JVM 互斥；文件锁协调共享密钥目录的其他 Java 进程。
    private static final Object GENERATION_LOCK = new Object();

    public FileInternalTokenSource(
            @Value("${internal.token-file:.secrets/internal-token}") String tokenFile,
            @Value("${internal.token:}") String explicitToken) {
        this.tokenFile = Paths.get(tokenFile).toAbsolutePath().normalize();
        this.explicitToken = explicitToken == null ? "" : explicitToken.trim();
        if (!this.explicitToken.isEmpty()) {
            log.warn("[InternalToken] 检测到显式的 internal.token（环境变量 INTERNAL_TOKEN），"
                            + "将优先使用它并忽略密钥文件 {}。请确保 Python 侧配置了同一个值，"
                            + "否则内部接口一律 401", this.tokenFile);
        }
    }

    @Override
    public String token() {
        if (!explicitToken.isEmpty()) {
            return explicitToken;
        }
        String fromFile = readOrCreate();
        return fromFile == null ? "" : fromFile;
    }

    /** 每次读取体积极小的文件，缺失或为空时由 Java 负责生成。 */
    private String readOrCreate() {
        try {
            String current = readExisting();
            if (!current.isEmpty()) {
                return current;
            }
            synchronized (GENERATION_LOCK) {
                Files.createDirectories(tokenFile.getParent());
                Path lockFile = tokenFile.resolveSibling(tokenFile.getFileName() + ".lock");
                try (FileChannel channel = FileChannel.open(lockFile,
                        StandardOpenOption.CREATE, StandardOpenOption.WRITE);
                     FileLock ignored = channel.lock()) {
                    // 获取锁后重新读取，避免两个启动过程各生成一次。
                    current = readExisting();
                    return current.isEmpty() ? generateAndStore() : current;
                }
            }
        } catch (IOException | RuntimeException e) {
            log.error("[InternalToken] 无法读取或生成内部密钥文件: {} ({})",
                    tokenFile, e.getClass().getSimpleName());
            return "";
        }
    }

    private String readExisting() throws IOException {
        if (!Files.exists(tokenFile)) {
            return "";
        }
        if (!Files.isRegularFile(tokenFile)) {
            throw new IOException("Internal token path is not a regular file");
        }
        return Files.readString(tokenFile, StandardCharsets.UTF_8).trim();
    }

    private String generateAndStore() throws IOException {
        Path parent = tokenFile.getParent();
        if (parent != null) {
            Files.createDirectories(parent);
        }
        byte[] raw = new byte[TOKEN_BYTES];
        new SecureRandom().nextBytes(raw);
        String token = Base64.getUrlEncoder().withoutPadding().encodeToString(raw);

        // 在同目录生成独立临时文件，先收紧权限，再原子替换。
        Path temp = Files.createTempFile(parent, ".internal-token-", ".tmp");
        try {
            restrictPermissions(temp);
            Files.writeString(temp, token, StandardCharsets.UTF_8,
                    StandardOpenOption.WRITE, StandardOpenOption.TRUNCATE_EXISTING);
            try {
                Files.move(temp, tokenFile, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
            } catch (AtomicMoveNotSupportedException e) {
                Files.move(temp, tokenFile, StandardCopyOption.REPLACE_EXISTING);
            }
            restrictPermissions(tokenFile);
        } finally {
            Files.deleteIfExists(temp);
        }

        log.info("[InternalToken] 已生成内部调用密钥: {}（{} 字符）", tokenFile, token.length());
        return token;
    }

    /** POSIX 下收紧到 600；Windows 没有该模型，忽略即可 */
    private void restrictPermissions(Path path) {
        try {
            Files.setPosixFilePermissions(path, PosixFilePermissions.fromString("rw-------"));
        } catch (UnsupportedOperationException | IOException ignored) {
            // Windows / 非 POSIX 文件系统
        }
    }
}
