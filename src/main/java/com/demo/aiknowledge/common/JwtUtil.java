package com.demo.aiknowledge.common;

import io.jsonwebtoken.Claims;
import io.jsonwebtoken.Jws;
import io.jsonwebtoken.Jwts;
import io.jsonwebtoken.SignatureAlgorithm;
import io.jsonwebtoken.security.Keys;
import jakarta.annotation.PostConstruct;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import java.nio.charset.StandardCharsets;
import java.security.Key;
import java.security.MessageDigest;
import java.util.Date;
import java.util.HashMap;
import java.util.HexFormat;
import java.util.Map;

@Component
public class JwtUtil {
    public static final String ACCESS = "access";
    public static final String REFRESH = "refresh";
    public static final String USER = "USER";
    public static final String ADMIN = "ADMIN";
    public static final String CREDENTIAL_STAMP = "credentialStamp";

    private String secret;

    @PostConstruct
    void initializeSecret() {
        secret = JwtSecretSource.load();
    }
    @Value("${jwt.expiration:3600000}")
    private long expiration;
    @Value("${jwt.refresh-expiration:86400000}")
    private long refreshExpiration;

    private byte[] secretBytes() {
        return secret.getBytes(StandardCharsets.UTF_8);
    }
    private Key getSigningKey() {
        return Keys.hmacShaKeyFor(secretBytes());
    }

    /** Domain-separated keyed fingerprint: no password or stored BCrypt hash in a JWT.
     * The Python verifier uses this exact UTF-8/hex wire format. */
    public String credentialStamp(String role, Long id, String stored) {
        if (!validRole(role) || id == null || id <= 0 || stored == null || stored.isEmpty()) {
            throw new IllegalArgumentException("Invalid credential identity");
        }
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(secretBytes(), "HmacSHA256"));
            String payload = "agentcraft:credential-stamp:v1\u0000" + role + "\u0000" + id + "\u0000" + stored;
            return HexFormat.of().formatHex(mac.doFinal(payload.getBytes(StandardCharsets.UTF_8)));
        } catch (java.security.GeneralSecurityException e) {
            throw new IllegalStateException("Credential verification unavailable");
        }
    }

    public boolean matchesStamp(String role, Long id, String stored, String presented) {
        if (stored == null || stored.isEmpty() || presented == null || !presented.matches("[0-9a-f]{64}")) return false;
        try {
            return MessageDigest.isEqual(credentialStamp(role, id, stored).getBytes(StandardCharsets.US_ASCII),
                    presented.getBytes(StandardCharsets.US_ASCII));
        } catch (IllegalArgumentException e) {
            return false;
        }
    }

    public String generateAccessToken(Long id, String role, String stored, Map<String, Object> extra) {
        Map<String, Object> claims = new HashMap<>(extra);
        return issue(id, role, stored, ACCESS, expiration, claims);
    }

    public String generateRefreshToken(Long id, String role, String stored) {
        return issue(id, role, stored, REFRESH, refreshExpiration, new HashMap<>());
    }

    private String issue(Long id, String role, String stored, String kind, long ttl, Map<String, Object> claims) {
        claims.put("userId", id);
        claims.put("role", role);
        claims.put("tokenType", kind);
        claims.put(CREDENTIAL_STAMP, credentialStamp(role, id, stored));
        Date now = new Date();
        return Jwts.builder().setClaims(claims).setSubject(id.toString()).setIssuedAt(now)
                .setExpiration(new Date(now.getTime() + ttl))
                .signWith(getSigningKey(), SignatureAlgorithm.HS256).compact();
    }

    public Claims parseToken(String token) {
        Jws<Claims> jws = Jwts.parserBuilder().setSigningKey(getSigningKey()).build().parseClaimsJws(token);
        if (!"HS256".equals(jws.getHeader().getAlgorithm())) throw new IllegalArgumentException("Unsupported JWT algorithm");
        return jws.getBody();
    }

    public Long requireIdentity(Claims claims, String kind, String expectedRole) {
        Object uid = claims.get("userId");
        String role = claims.get("role", String.class);
        String stamp = claims.get(CREDENTIAL_STAMP, String.class);
        if (!(uid instanceof Integer || uid instanceof Long) || !validRole(role)
                || (expectedRole != null && !expectedRole.equals(role))
                || !kind.equals(claims.get("tokenType", String.class))
                || claims.getExpiration() == null || stamp == null || !stamp.matches("[0-9a-f]{64}")) {
            throw new IllegalArgumentException("Invalid JWT claims");
        }
        long id = ((Number) uid).longValue();
        if (id <= 0 || !Long.toString(id).equals(claims.getSubject())) {
            throw new IllegalArgumentException("Invalid JWT subject");
        }
        return id;
    }

    public static boolean validRole(String role) {
        return USER.equals(role) || ADMIN.equals(role);
    }

    public boolean validateToken(String token) {
        try { parseToken(token); return true; } catch (Exception e) { return false; }
    }
    public String getSubject(String token) { return parseToken(token).getSubject(); }
    public Date getExpiration(String token) { return parseToken(token).getExpiration(); }
}
