package com.demo.aiknowledge.common;

/** Carry the verified stamp into short account transactions for in-lock revalidation. */
public record CredentialAuthenticationDetails(String stamp) {
    @Override public String toString() { return "[credential details redacted]"; }
}
