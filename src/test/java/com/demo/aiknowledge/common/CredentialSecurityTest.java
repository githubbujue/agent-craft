package com.demo.aiknowledge.common;

import com.demo.aiknowledge.config.JwtFilter;
import com.demo.aiknowledge.controller.AuthController;
import com.demo.aiknowledge.dto.UpdateUserRequest;
import com.demo.aiknowledge.entity.Admin;
import com.demo.aiknowledge.entity.User;
import com.demo.aiknowledge.exception.BusinessException;
import com.demo.aiknowledge.mapper.AdminMapper;
import com.demo.aiknowledge.mapper.UserMapper;
import com.demo.aiknowledge.service.AuthService;
import com.demo.aiknowledge.service.CredentialVerifier;
import com.fasterxml.jackson.databind.ObjectMapper;
import io.jsonwebtoken.Claims;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import java.nio.charset.StandardCharsets;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.*;

class CredentialSecurityTest {
    private static final String SYNTHETIC_SIGNING = "synthetic-java-python-stamp-fixture-key-only-long";
    private JwtUtil jwt;
    @BeforeEach void setup() {
        jwt = new JwtUtil();
        ReflectionTestUtils.setField(jwt, "secret", SYNTHETIC_SIGNING);
        ReflectionTestUtils.setField(jwt, "expiration", 600000L);
        ReflectionTestUtils.setField(jwt, "refreshExpiration", 600000L);
    }
    @AfterEach void clear() { SecurityContextHolder.clearContext(); }

    @Test void bcryptNeverAcceptsStoredHashAsPasswordAndBoundsUtf8() {
        String current="synthetic-legacy";
        String hash=PasswordPolicy.hash(current);
        assertTrue(PasswordPolicy.matches(current, hash));
        assertFalse(PasswordPolicy.matches(hash, hash));
        assertTrue(PasswordPolicy.matches(current, current));
        assertTrue(PasswordPolicy.shouldMigrate(current, current));
        assertFalse(PasswordPolicy.matches("$2a$malformed", "$2a$malformed"));
        assertDoesNotThrow(() -> PasswordPolicy.requireNew("中".repeat(24)));
        assertThrows(BusinessException.class, () -> PasswordPolicy.requireNew("中".repeat(25)));
        assertThrows(BusinessException.class, () -> PasswordPolicy.requireNew("short"));
        assertThrows(BusinessException.class, () -> PasswordPolicy.requireNew(" ".repeat(8)));
    }

    @Test void roleAndCredentialStampAndTokenKindAreBound() throws Exception {
        String stored=PasswordPolicy.hash("synthetic-old");
        String changed=PasswordPolicy.hash("synthetic-new");
        String access=jwt.generateAccessToken(19L, JwtUtil.ADMIN, stored, Map.of());
        Claims claims=jwt.parseToken(access);
        assertEquals(19L, jwt.requireIdentity(claims,"access","ADMIN"));
        assertEquals("ADMIN",claims.get("role"));
        String stamp=claims.get(JwtUtil.CREDENTIAL_STAMP,String.class);
        Mac mac=Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(SYNTHETIC_SIGNING.getBytes(StandardCharsets.UTF_8),"HmacSHA256"));
        assertEquals(HexFormat.of().formatHex(mac.doFinal(("agentcraft:credential-stamp:v1\0"+"ADMIN"+"\0"+"19"+"\0"+stored)
                .getBytes(StandardCharsets.UTF_8))),stamp);
        assertTrue(jwt.matchesStamp("ADMIN",19L,stored,stamp));
        assertFalse(jwt.matchesStamp("ADMIN",19L,changed,stamp));
        assertFalse(jwt.matchesStamp("USER",19L,stored,stamp));
        assertThrows(IllegalArgumentException.class, () -> jwt.requireIdentity(claims,"refresh","ADMIN"));
        Claims refresh=jwt.parseToken(jwt.generateRefreshToken(19L,"ADMIN",stored));
        assertThrows(IllegalArgumentException.class, () -> jwt.requireIdentity(refresh,"refresh","USER"));
        claims.remove(JwtUtil.CREDENTIAL_STAMP);
        assertThrows(IllegalArgumentException.class, () -> jwt.requireIdentity(claims,"access",null));
    }

    @Test void verifierRejectsStaleAndWrongRoleAndMissingAccount() {
        var config = new com.baomidou.mybatisplus.core.MybatisConfiguration();
        var assistant = new org.apache.ibatis.builder.MapperBuilderAssistant(config, "credential-test");
        assistant.setCurrentNamespace("credential-test");
        com.baomidou.mybatisplus.core.metadata.TableInfoHelper.initTableInfo(assistant, Admin.class);
        com.baomidou.mybatisplus.core.metadata.TableInfoHelper.initTableInfo(assistant, User.class);
        AdminMapper admins=mock(AdminMapper.class); UserMapper users=mock(UserMapper.class);
        Admin admin=new Admin();admin.setId(8L);admin.setPassword(PasswordPolicy.hash("same-test-admin"));
        User user=new User();user.setId(8L);user.setStatus(1);user.setPassword(PasswordPolicy.hash("same-test-user"));
        when(admins.selectOne(any())).thenReturn(admin);when(users.selectOne(any())).thenReturn(user);
        CredentialVerifier verifier=new CredentialVerifier(jwt,admins,users);
        Claims adminClaim=jwt.parseToken(jwt.generateAccessToken(8L,"ADMIN",admin.getPassword(),Map.of()));
        Claims userClaim=jwt.parseToken(jwt.generateAccessToken(8L,"USER",user.getPassword(),Map.of()));
        assertEquals(8L,verifier.requireAccessIdentity(adminClaim));
        assertEquals(8L,verifier.requireAccessIdentity(userClaim));
        admin.setPassword(PasswordPolicy.hash("changed-test-admin"));
        assertThrows(IllegalArgumentException.class, () -> verifier.requireAccessIdentity(adminClaim));
        assertEquals(8L,verifier.requireAccessIdentity(userClaim));
        user.setStatus(0);
        assertThrows(IllegalArgumentException.class, () -> verifier.requireAccessIdentity(userClaim));
        when(admins.selectOne(any())).thenReturn(null);
        assertThrows(IllegalArgumentException.class, () -> verifier.requireAccessIdentity(adminClaim));
    }

    @Test void updateRejectsOtherRoleAndExternalUserIdBeforeServiceCall() {
        AuthService service=mock(AuthService.class);
        AuthController controller=new AuthController(service);
        UpdateUserRequest request=new UpdateUserRequest();request.setUserId(2L);request.setUsername("synthetic");
        setAuth(1L,"USER");
        assertThrows(BusinessException.class, () -> controller.updateUserInfo(request));verifyNoInteractions(service);
        request.setUserId(1L);setAuth(1L,"ADMIN");
        assertThrows(BusinessException.class, () -> controller.updateUserInfo(request));verifyNoInteractions(service);
        setAuth(1L,"USER");
        controller.updateUserInfo(request);
        verify(service).updateUserInfo(eq(1L),eq("teststamp"),eq("synthetic"),isNull(),isNull());
    }

    private void setAuth(long id, String role) {
        var a=new UsernamePasswordAuthenticationToken(Long.toString(id),null,List.of(new SimpleGrantedAuthority("ROLE_"+role)));
        a.setDetails(new CredentialAuthenticationDetails("teststamp"));
        SecurityContextHolder.getContext().setAuthentication(a);
    }

    @Test void credentialFieldsNeverSerializeOrAppearInGeneratedToString() throws Exception {
        Admin a=new Admin();User u=new User();
        a.setPassword("synthetic-sensitive");u.setPassword("synthetic-sensitive");
        UpdateUserRequest request=new UpdateUserRequest();
        request.setPassword("synthetic-sensitive");request.setCurrentPassword("synthetic-sensitive");
        ObjectMapper mapper=new ObjectMapper();
        assertFalse(mapper.writeValueAsString(a).contains("synthetic-sensitive"));
        assertFalse(mapper.writeValueAsString(u).contains("synthetic-sensitive"));
        assertFalse(a.toString().contains("synthetic-sensitive"));
        assertFalse(u.toString().contains("synthetic-sensitive"));
        assertFalse(request.toString().contains("synthetic-sensitive"));
    }
    @Test void staleTokenReturns401ButPublicLoginStillRuns() throws Exception {
        CredentialVerifier verifier=mock(CredentialVerifier.class);
        JwtFilter filter=new JwtFilter(jwt,verifier);
        MockHttpServletRequest protectedRequest=new MockHttpServletRequest("GET","/api/admin/users");
        protectedRequest.addHeader("Authorization","Bearer invalid-synthetic");
        MockHttpServletResponse denied=new MockHttpServletResponse();
        var deniedChain=new org.springframework.mock.web.MockFilterChain();
        filter.doFilter(protectedRequest,denied,deniedChain);
        assertEquals(401,denied.getStatus());
        assertNull(deniedChain.getRequest());
        assertFalse(denied.getContentAsString().contains("invalid-synthetic"));

        MockHttpServletRequest publicRequest=new MockHttpServletRequest("POST","/api/admin/login");
        publicRequest.addHeader("Authorization","Bearer invalid-synthetic");
        MockHttpServletResponse allowed=new MockHttpServletResponse();
        var publicChain=new org.springframework.mock.web.MockFilterChain();
        filter.doFilter(publicRequest,allowed,publicChain);
        assertNotNull(publicChain.getRequest());
        verifyNoInteractions(verifier);
    }
}
