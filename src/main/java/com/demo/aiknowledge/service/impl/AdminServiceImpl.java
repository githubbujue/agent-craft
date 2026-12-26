package com.demo.aiknowledge.service.impl;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.demo.aiknowledge.common.ErrorCode;
import com.demo.aiknowledge.common.JwtUtil;
import com.demo.aiknowledge.common.PasswordPolicy;
import com.demo.aiknowledge.entity.Admin;
import com.demo.aiknowledge.exception.BusinessException;
import com.demo.aiknowledge.mapper.AdminMapper;
import com.demo.aiknowledge.service.AdminService;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.HashMap;
import java.util.Map;

@Service
@RequiredArgsConstructor
public class AdminServiceImpl implements AdminService {
    private final AdminMapper adminMapper;
    private final JwtUtil jwtUtil;

    @Override
    @Transactional
    public Map<String, Object> login(String username, String password) {
        if (username == null || username.isBlank() || !PasswordPolicy.validCurrent(password)) {
            throw new BusinessException(ErrorCode.INVALID_PASSWORD, "用户名或密码错误");
        }
        Admin admin = adminMapper.selectOne(new LambdaQueryWrapper<Admin>()
                .eq(Admin::getUsername, username).last("FOR UPDATE"));
        if (admin == null || !PasswordPolicy.matches(password, admin.getPassword())) {
            throw new BusinessException(ErrorCode.INVALID_PASSWORD, "用户名或密码错误");
        }
        // Legacy plaintext is migrated only after a successful login, under the same lock.
        if (PasswordPolicy.shouldMigrate(password, admin.getPassword())) {
            persistPassword(admin, PasswordPolicy.hash(password));
        }
        Map<String, Object> claims = new HashMap<>();
        claims.put("username", admin.getUsername());
        String accessToken = jwtUtil.generateAccessToken(admin.getId(), JwtUtil.ADMIN, admin.getPassword(), claims);
        String refreshToken = jwtUtil.generateRefreshToken(admin.getId(), JwtUtil.ADMIN, admin.getPassword());
        Map<String, Object> result = new HashMap<>();
        result.put("accessToken", accessToken);
        result.put("refreshToken", refreshToken);
        result.put("tokenType", "Bearer");
        result.put("admin", admin);
        return result;
    }

    @Override
    @Transactional
    public void changePassword(Long adminId, String stamp, String currentPassword, String newPassword) {
        PasswordPolicy.requireNew(newPassword);
        Admin admin = adminMapper.selectOne(new LambdaQueryWrapper<Admin>()
                .eq(Admin::getId, adminId).last("FOR UPDATE"));
        if (admin == null || !jwtUtil.matchesStamp(JwtUtil.ADMIN, adminId, admin.getPassword(), stamp)) {
            throw new BusinessException(ErrorCode.INVALID_TOKEN);
        }
        if (!PasswordPolicy.matches(currentPassword, admin.getPassword())) {
            throw new BusinessException(ErrorCode.INVALID_PASSWORD, "当前密码错误");
        }
        if (PasswordPolicy.matches(newPassword, admin.getPassword())) {
            throw new BusinessException(ErrorCode.INVALID_PARAMS, "新密码必须与当前密码不同");
        }
        persistPassword(admin, PasswordPolicy.hash(newPassword));
        // Tokens are invalidated by the changed stored credential stamp after commit.
    }

    private void persistPassword(Admin admin, String hash) {
        if (adminMapper.update(null, new LambdaUpdateWrapper<Admin>()
                .eq(Admin::getId, admin.getId()).set(Admin::getPassword, hash)) != 1) {
            throw new BusinessException(ErrorCode.SYSTEM_ERROR);
        }
        admin.setPassword(hash);
    }
}
