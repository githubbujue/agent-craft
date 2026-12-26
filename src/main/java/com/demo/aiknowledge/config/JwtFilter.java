package com.demo.aiknowledge.config;

import com.demo.aiknowledge.common.CredentialAuthenticationDetails;
import com.demo.aiknowledge.common.JwtUtil;
import com.demo.aiknowledge.service.CredentialVerifier;
import io.jsonwebtoken.Claims;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;
import java.util.List;
import java.util.Set;

@Component
@Slf4j
@RequiredArgsConstructor
public class JwtFilter extends OncePerRequestFilter {
    private static final Set<String> PUBLIC_POSTS = Set.of("/api/auth/login", "/api/auth/register",
            "/api/auth/sendCode", "/api/auth/refresh", "/api/admin/login");
    private final JwtUtil jwtUtil;
    private final CredentialVerifier verifier;

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response,
                                    FilterChain filterChain) throws ServletException, IOException {
        if ("OPTIONS".equalsIgnoreCase(request.getMethod())
                || ("POST".equalsIgnoreCase(request.getMethod()) && PUBLIC_POSTS.contains(request.getRequestURI()))
                || ("GET".equalsIgnoreCase(request.getMethod()) && request.getRequestURI().startsWith("/api/chat/view/image/"))) {
            filterChain.doFilter(request, response);
            return;
        }
        String authorization = request.getHeader("Authorization");
        if (authorization != null && authorization.startsWith("Bearer ")) {
            try {
                Claims claims = jwtUtil.parseToken(authorization.substring(7));
                Long id = verifier.requireAccessIdentity(claims);
                String role = claims.get("role", String.class);
                UsernamePasswordAuthenticationToken authentication = new UsernamePasswordAuthenticationToken(
                        id.toString(), null, List.of(new SimpleGrantedAuthority("ROLE_" + role)));
                authentication.setDetails(new CredentialAuthenticationDetails(claims.get(JwtUtil.CREDENTIAL_STAMP, String.class)));
                SecurityContextHolder.getContext().setAuthentication(authentication);
            } catch (Exception invalid) {
                // Fail closed on invalid, stale or unverifiable credentials. Do not log
                // exception messages, credentials, claims, or request contents.
                SecurityContextHolder.clearContext();
                log.debug("JWT authentication rejected");
                // Supplied but stale/invalid access token is an authentication failure;
                // the frontend can refresh or take the matching role back to login.
                response.setStatus(HttpServletResponse.SC_UNAUTHORIZED);
                response.setHeader("WWW-Authenticate", "Bearer");
                response.setContentType("application/json");
                response.getWriter().write("{\"code\":4010,\"message\":\"Invalid token\"}");
                return;
            }
        }
        filterChain.doFilter(request, response);
    }
}
