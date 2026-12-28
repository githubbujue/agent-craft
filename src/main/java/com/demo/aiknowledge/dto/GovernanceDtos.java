package com.demo.aiknowledge.dto;

import com.fasterxml.jackson.annotation.JsonIgnore;
import lombok.Data;
import java.time.LocalDateTime;
import java.util.List;

/** Explicit governance projections: never serialize filesystem paths, hashes, or processing errors. */
public final class GovernanceDtos {
    private GovernanceDtos() {}
    public record Capability(boolean superAdmin) {}
    public record Page<T>(List<T> items, long total, int page, int size) {}
    public record ReasonRequest(String reasonCode) {}
    public record RenameRequest(String name, String reasonCode) {}
    public record DeleteRequest(String reasonCode, Boolean confirm) {}

    @Data public static class Library {
        private Long id;
        private String name;
        private String visibility;
        private Long ownerId;
        private String status;
        private String description;
    }
    @Data public static class Document {
        private Long id;
        private Long kbId;
        private String docName;
        private String status;
        private String archiveFromStatus;
        private LocalDateTime createTime;
        private Long ownerId;
        private String visibility;
    }
    /** Only the service uses this projection, after a durable ATTEMPT. */
    @Data public static class Target {
        private Long id;
        private Long kbId;
        private Long ownerId;
    }
    @Data public static class FileRow extends Document {
        @JsonIgnore @lombok.ToString.Exclude private String filePath;
    }
    @Data public static class Audit {
        private Long id;
        private String requestId;
        private Long actorAdminId;
        private String action;
        private Long targetOwnerId;
        private Long targetKbId;
        private Long targetDocId;
        private String phase;
        private String outcome;
        private String reasonCode;
        private String resultCode;
        private LocalDateTime createdAt;
    }
}
