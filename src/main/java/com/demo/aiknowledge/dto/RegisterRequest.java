package com.demo.aiknowledge.dto;

import lombok.Data;
import lombok.ToString;

@Data
public class RegisterRequest {
    private String phone;
    @ToString.Exclude
    private String code;
    @ToString.Exclude
    private String password;
    private String username;
}
