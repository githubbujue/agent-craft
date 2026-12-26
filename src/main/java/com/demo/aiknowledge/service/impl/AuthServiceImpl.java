package com.demo.aiknowledge.service.impl;

import com.aliyuncs.DefaultAcsClient;
import com.aliyuncs.IAcsClient;
import com.aliyuncs.dysmsapi.model.v20170525.SendSmsRequest;
import com.aliyuncs.dysmsapi.model.v20170525.SendSmsResponse;
import com.aliyuncs.profile.DefaultProfile;
import com.aliyuncs.exceptions.ClientException;
import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.demo.aiknowledge.common.PasswordPolicy;
import io.jsonwebtoken.Claims;
import org.springframework.transaction.annotation.Transactional;
import com.demo.aiknowledge.common.JwtUtil;
import com.demo.aiknowledge.common.SensitiveWordUtil;
import com.demo.aiknowledge.entity.User;
import com.demo.aiknowledge.mapper.UserMapper;
import com.demo.aiknowledge.service.AuthService;
import com.demo.aiknowledge.common.ErrorCode;
import com.demo.aiknowledge.exception.BusinessException;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import java.time.LocalDateTime;
import java.util.HashMap;
import java.util.Map;
import java.util.Random;
import java.util.concurrent.TimeUnit;
import java.util.regex.Pattern;

@Service
@Slf4j
@RequiredArgsConstructor
public class AuthServiceImpl implements AuthService {

    private final UserMapper userMapper;
    private final StringRedisTemplate redisTemplate;
    private final SensitiveWordUtil sensitiveWordUtil;
    private final JwtUtil jwtUtil;

    @Value("${aliyun.sms.accessKeyId}")
    private String accessKeyId;

    @Value("${aliyun.sms.accessKeySecret}")
    private String accessKeySecret;

    @Value("${aliyun.sms.signName}")
    private String signName;

    @Value("${aliyun.sms.templateCode}")
    private String templateCode;

    private static final String SMS_CODE_PREFIX = "sms:code:";
    private static final long SMS_CODE_EXPIRE = 5; // 5分钟

    @Override
    public void sendSmsCode(String phone) {
        if (!isValidPhone(phone)) {
            throw new BusinessException(ErrorCode.INVALID_PHONE_FORMAT);
        }

        // 生成6位随机验证码
        String code = String.valueOf(new Random().nextInt(900000) + 100000);
        
        // 临时使用控制台打印验证码，模拟发送成功
        log.info("【模拟短信】验证码已发送至 {}: {}", phone, code);
        redisTemplate.opsForValue().set(SMS_CODE_PREFIX + phone, code, SMS_CODE_EXPIRE, TimeUnit.MINUTES);
        
        /* 暂时注释阿里云短信服务代码
        try {
            // 调用阿里云短信服务
            DefaultProfile profile = DefaultProfile.getProfile("cn-hangzhou", accessKeyId, accessKeySecret);
            IAcsClient client = new DefaultAcsClient(profile);

            SendSmsRequest request = new SendSmsRequest();
            request.setPhoneNumbers(phone);
            request.setSignName(signName);
            request.setTemplateCode(templateCode);
            request.setTemplateParam("{\"code\":\"" + code + "\"}");

            SendSmsResponse response = client.getAcsResponse(request);
            
            if ("OK".equals(response.getCode())) {
                log.info("Send SMS code {} to phone {} success", code, phone);
                // 存入 Redis，设置5分钟过期
                redisTemplate.opsForValue().set(SMS_CODE_PREFIX + phone, code, SMS_CODE_EXPIRE, TimeUnit.MINUTES);
            } else {
                log.error("Send SMS failed: {}, message: {}", response.getCode(), response.getMessage());
                throw new BusinessException(ErrorCode.SYSTEM_ERROR, "短信发送失败: " + response.getMessage());
            }
        } catch (ClientException e) {
            log.error("Aliyun SMS Client Exception", e);
            throw new BusinessException(ErrorCode.SYSTEM_ERROR, "短信服务异常");
        }
        */
    }

    @Override
    @Transactional
    public Map<String, Object> register(String phone, String code, String password, String username) {
        // 1. 基础校验
        if (!isValidPhone(phone)) {
            throw new BusinessException(ErrorCode.INVALID_PHONE_FORMAT);
        }
        if (!StringUtils.hasText(code)) {
            throw new BusinessException(ErrorCode.VERIFICATION_CODE_REQUIRED);
        }
        PasswordPolicy.requireRegistration(password);

        // 2. 校验验证码
        String cachedCode = redisTemplate.opsForValue().get(SMS_CODE_PREFIX + phone);
        if (cachedCode == null) {
            throw new BusinessException(ErrorCode.VERIFICATION_CODE_EXPIRED);
        }
        if (!cachedCode.equals(code)) {
            throw new BusinessException(ErrorCode.INVALID_VERIFICATION_CODE);
        }

        // 3. 检查手机号是否已存在
        User existingUser = userMapper.selectOne(new LambdaQueryWrapper<User>().eq(User::getPhone, phone));
        if (existingUser != null) {
            throw new BusinessException(ErrorCode.PHONE_ALREADY_REGISTERED);
        }

        // 4. 用户名敏感词校验
        String finalUsername = StringUtils.hasText(username) ? username : "User_" + phone.substring(7);
        if (sensitiveWordUtil.contains(finalUsername)) {
            throw new BusinessException(ErrorCode.USERNAME_SENSITIVE);
        }

        // 5. 创建用户
        User user = new User();
        user.setPhone(phone);
        user.setPassword(PasswordPolicy.hash(password)); // BCrypt
        user.setUsername(finalUsername);
        user.setCreateTime(LocalDateTime.now());
        user.setStatus(1);
        
        userMapper.insert(user);
        
        // 注册成功后删除验证码
        redisTemplate.delete(SMS_CODE_PREFIX + phone);
        
        // 生成JWT token
        return generateTokenResponse(user);
    }

    private boolean isValidPhone(String phone) {
        return phone != null && Pattern.matches("^1[3-9]\\d{9}$", phone);
    }

    @Override
    @Transactional
    public Map<String, Object> login(String phone, String password) {
        if (!isValidPhone(phone)) {
            throw new BusinessException(ErrorCode.INVALID_PHONE_FORMAT);
        }
        User user = userMapper.selectOne(new LambdaQueryWrapper<User>().eq(User::getPhone, phone).last("FOR UPDATE"));
        if (user == null) {
            throw new BusinessException(ErrorCode.USER_NOT_FOUND);
        }
        if (!Integer.valueOf(1).equals(user.getStatus())) {
            throw new BusinessException(ErrorCode.FORBIDDEN);
        }
        if (!PasswordPolicy.matches(password, user.getPassword())) {
            throw new BusinessException(ErrorCode.INVALID_PASSWORD);
        }
        if (PasswordPolicy.shouldMigrate(password, user.getPassword())) {
            String hash = PasswordPolicy.hash(password);
            if (userMapper.update(null, new LambdaUpdateWrapper<User>().eq(User::getId, user.getId())
                    .set(User::getPassword, hash)) != 1) throw new BusinessException(ErrorCode.SYSTEM_ERROR);
            user.setPassword(hash);
        }
        return generateTokenResponse(user);
    }

    @Override
    @Transactional
    public User updateUserInfo(Long userId, String stamp, String username, String currentPassword, String password) {
        User user = userMapper.selectOne(new LambdaQueryWrapper<User>().eq(User::getId, userId).last("FOR UPDATE"));
        if (user == null || !Integer.valueOf(1).equals(user.getStatus())
                || !jwtUtil.matchesStamp(JwtUtil.USER, userId, user.getPassword(), stamp)) {
            throw new BusinessException(ErrorCode.INVALID_TOKEN);
        }
        if (username == null && password == null) {
            throw new BusinessException(ErrorCode.INVALID_PARAMS);
        }
        LambdaUpdateWrapper<User> update = new LambdaUpdateWrapper<User>().eq(User::getId, userId);
        if (username != null) {
            if (username.isBlank() || username.codePointCount(0, username.length()) > 50) {
                throw new BusinessException(ErrorCode.INVALID_PARAMS, "用户名不符合长度要求");
            }
            if (sensitiveWordUtil.contains(username)) throw new BusinessException(ErrorCode.USERNAME_SENSITIVE);
            user.setUsername(username);
            update.set(User::getUsername, username);
        }
        if (password != null) {
            PasswordPolicy.requireNew(password);
            if (!PasswordPolicy.matches(currentPassword, user.getPassword())) {
                throw new BusinessException(ErrorCode.INVALID_PASSWORD, "当前密码错误");
            }
            if (PasswordPolicy.matches(password, user.getPassword())) {
                throw new BusinessException(ErrorCode.INVALID_PARAMS, "新密码必须与当前密码不同");
            }
            String hash = PasswordPolicy.hash(password);
            user.setPassword(hash);
            update.set(User::getPassword, hash);
        }
        if (userMapper.update(null, update) != 1) throw new BusinessException(ErrorCode.SYSTEM_ERROR);
        return user;
    }

    @Override
    public Map<String, Object> refreshToken(String token) {
        if (token == null || !token.startsWith("Bearer ")) {
            throw new BusinessException(ErrorCode.INVALID_TOKEN);
        }
        try {
            Claims claims = jwtUtil.parseToken(token.substring(7));
            Long id = jwtUtil.requireIdentity(claims, JwtUtil.REFRESH, JwtUtil.USER);
            User user = userMapper.selectById(id);
            if (user != null && Integer.valueOf(1).equals(user.getStatus())
                    && jwtUtil.matchesStamp(JwtUtil.USER, id, user.getPassword(),
                        claims.get(JwtUtil.CREDENTIAL_STAMP, String.class))) {
                return generateTokenResponse(user);
            }
        } catch (Exception ignored) {
            // Do not log token, claims, exception details, or credential data.
        }
        throw new BusinessException(ErrorCode.INVALID_TOKEN);
    }

    private Map<String, Object> generateTokenResponse(User user) {
        Map<String, Object> claims = new HashMap<>();
        claims.put("userId", user.getId());
        claims.put("phone", user.getPhone());
        claims.put("username", user.getUsername());
        claims.put("role", "USER"); // 默认角色

        String accessToken = jwtUtil.generateAccessToken(user.getId(), JwtUtil.USER, user.getPassword(), claims);
        String refreshToken = jwtUtil.generateRefreshToken(user.getId(), JwtUtil.USER, user.getPassword());

        Map<String, Object> response = new HashMap<>();
        response.put("user", user);
        response.put("accessToken", accessToken);
        response.put("refreshToken", refreshToken);
        response.put("tokenType", "Bearer");

        return response;
    }
}
