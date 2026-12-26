package com.demo.aiknowledge.dto;

import lombok.Data;
import lombok.ToString;

@Data
public class ChangePasswordRequest {
    @ToString.Exclude
    private String currentPassword;
    @ToString.Exclude
    private String newPassword;
}
