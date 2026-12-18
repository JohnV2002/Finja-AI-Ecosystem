/*
 * Project: J. Apps - AI-Coding Tooling
 * Module: jcomm (Java) / JcommVectorCheck.java
 * Author: J. Apps (JohnV2002 / Sodakiller1)
 * Version: 0.7.0
 * Description: Checks JcommSigner against the frozen jcomm-v1 test vector (run: java JcommVectorCheck.java).
 * New in v0.3.0: First version.
 * Copyright: MIT (c) 2026 J. Apps
 */
import de.jappshome.jcomm.JcommSigner;
import java.nio.charset.StandardCharsets;
import java.util.Map;

public final class JcommVectorCheck {
    public static void main(String[] args) {
        byte[] key = new byte[32];
        for (int i = 0; i < key.length; i++) {
            key[i] = (byte) i;
        }
        Map<String, String> headers = new JcommSigner("msr-velocity", key).sign(
            "POST", "/mc/v1/join", "probe=1", "{\"player\":\"Raccoon\"}".getBytes(StandardCharsets.UTF_8),
            1_765_000_000L, "AAAAAAAAAAAAAAAAAAAAAA");
        String expected = "jcomm=:3Wqjehn9oNQAQd6w5HA/k32E2Tge23KNuD/ioLjqZs8=:";
        if (!expected.equals(headers.get("Signature"))) {
            throw new IllegalStateException("vector mismatch: " + headers.get("Signature"));
        }
        System.out.println("jcomm-v1 vector OK");
    }
}
