package com.demo.aiknowledge.service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.demo.aiknowledge.common.JwtUtil;
import com.demo.aiknowledge.entity.Admin;
import com.demo.aiknowledge.entity.User;
import com.demo.aiknowledge.mapper.AdminMapper;
import com.demo.aiknowledge.mapper.UserMapper;
import io.jsonwebtoken.Claims;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Service;

@Service
@RequiredArgsConstructor
public class CredentialVerifier {
    private final JwtUtil jwtUtil;
    private final AdminMapper adminMapper;
    private final UserMapper userMapper;

    public Long requireAccessIdentity(Claims claims) {
        Long id = jwtUtil.requireIdentity(claims, JwtUtil.ACCESS, null);
        String role = claims.get("role", String.class);
        String stamp = claims.get(JwtUtil.CREDENTIAL_STAMP, String.class);
        String stored;
        if (JwtUtil.ADMIN.equals(role)) {
            Admin a = adminMapper.selectOne(new LambdaQueryWrapper<Admin>()
                    .select(Admin::getId, Admin::getPassword).eq(Admin::getId, id));
            stored = a == null ? null : a.getPassword();
        } else {
            User u = userMapper.selectOne(new LambdaQueryWrapper<User>()
                    .select(User::getId, User::getPassword, User::getStatus).eq(User::getId, id));
            stored = u == null || !Integer.valueOf(1).equals(u.getStatus()) ? null : u.getPassword();
        }
        if (!jwtUtil.matchesStamp(role, id, stored, stamp)) {
            throw new IllegalArgumentException("Expired credential");
        }
        return id;
    }
}
