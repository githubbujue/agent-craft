package com.demo.aiknowledge.service;

import com.demo.aiknowledge.entity.Admin;
import java.util.Map;

public interface AdminService {
    Map<String, Object> login(String username, String password);
    void changePassword(Long adminId, String stamp, String currentPassword, String newPassword);
}
