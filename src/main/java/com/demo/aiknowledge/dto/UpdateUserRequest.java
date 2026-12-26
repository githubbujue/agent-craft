package com.demo.aiknowledge.dto;

import lombok.Data;
import lombok.ToString;

@Data
public class UpdateUserRequest {
    // Only for backward-compatible clients. When present it must equal the JWT principal.
    private Long userId;
    private String username;
    @ToString.Exclude
    private String password;
    @ToString.Exclude
    private String currentPassword;
}
