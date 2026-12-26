package com.demo.aiknowledge.dto;

import lombok.Data;
import lombok.ToString;

@Data
public class LoginRequest {
    private String phone;
    @ToString.Exclude
    private String password;
}
