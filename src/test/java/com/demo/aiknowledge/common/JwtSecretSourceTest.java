package com.demo.aiknowledge.common;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.test.util.ReflectionTestUtils;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.*;

class JwtSecretSourceTest {
    @TempDir Path temp;
    static final String ONE = "synthetic-only-shared-key-A0123456789abcdef-ABCDEFGHIJKLM";
    static final String TWO = "synthetic-only-rotated-key-B0123456789abcdef-NOPQRSTUVWXYZ";

    private Path nativeFile() throws Exception {
        Files.writeString(temp.resolve("pom.xml"), "<project/>");
        Files.createDirectories(temp.resolve("python-service"));
        Files.writeString(temp.resolve("python-service/main.py"), "# synthetic fixture");
        Path dir = Files.createDirectories(temp.resolve(".secrets"));
        return dir.resolve("jwt-secret.local");
    }

    @Test void nativeSharedFileAndSubdirectoryResolve() throws Exception {
        Path p=nativeFile();
        Files.writeString(p, ONE + "\r\n");
        assertEquals(ONE, JwtSecretSource.resolve(Map.of(), temp));
        assertEquals(ONE, JwtSecretSource.resolve(Map.of(), temp.resolve("python-service")));
        assertEquals(ONE, JwtSecretSource.resolve(Map.of("JWT_SECRET_FILE", p.toString()), temp));
    }

    @Test void explicitEnvironmentWinsAndInvalidEnvironmentNeverFallsBack() throws Exception {
        Path p=nativeFile();
        Files.writeString(p,ONE);
        assertEquals(TWO,JwtSecretSource.resolve(Map.of("JWT_SECRET",TWO,"JWT_SECRET_FILE",p.toString()),temp));
        assertThrows(IllegalStateException.class,()->JwtSecretSource.resolve(Map.of("JWT_SECRET",""),temp));
        assertThrows(IllegalStateException.class,()->JwtSecretSource.resolve(Map.of("JWT_SECRET","short"),temp));
        assertThrows(IllegalStateException.class,()->JwtSecretSource.resolve(Map.of("JWT_SECRET_FILE","relative"),temp));
        assertThrows(IllegalStateException.class,()->JwtSecretSource.resolve(Map.of("JWT_SECRET_FILE",temp.resolve("missing").toString()),temp));
    }

    @Test void absentTooShortWeakAndMultilineFailClosed() throws Exception {
        Path p=nativeFile();
        assertThrows(IllegalStateException.class,()->JwtSecretSource.resolve(Map.of(),temp));
        for(String bad:new String[]{"","short","x".repeat(60),ONE+"\n"+TWO,ONE+" ",ONE+"\n\n"}){
            Files.writeString(p,bad);
            assertThrows(IllegalStateException.class,()->JwtSecretSource.resolve(Map.of(),temp));
        }
    }

    @Test void rotatingKeyInvalidatesOldJwtAndNewKeyWorks() {
        JwtUtil old=new JwtUtil(),fresh=new JwtUtil();
        for(JwtUtil j:new JwtUtil[]{old,fresh}){
            ReflectionTestUtils.setField(j,"expiration",60000L);
            ReflectionTestUtils.setField(j,"refreshExpiration",60000L);
        }
        ReflectionTestUtils.setField(old,"secret",ONE);
        ReflectionTestUtils.setField(fresh,"secret",TWO);
        String token=old.generateAccessToken(1L,"USER","synthetic-stored",Map.of());
        String refresh=old.generateRefreshToken(1L,"USER","synthetic-stored");
        assertFalse(fresh.validateToken(token));
        assertFalse(fresh.validateToken(refresh));
        String current=fresh.generateAccessToken(1L,"USER","synthetic-stored",Map.of());
        assertTrue(fresh.validateToken(current));
        assertFalse(old.validateToken(current));
    }
}
