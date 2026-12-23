/*
 * Project: J. Apps - AI-Coding Tooling
 * Module: jcomm (Java) / JcommSigner.java
 * Author: J. Apps (JohnV2002 / Sodakiller1)
 * Version: 0.8.0
 * Description: Caller side of the jcomm-v1 profile: RFC 9421 HMAC-SHA256 request signatures
 *              with an RFC 9530 Content-Digest. JDK only; copy this file into the calling project.
 * New in v0.3.0: First version (reproduces the Python test vector).
 * Copyright: MIT (c) 2026 J. Apps
 */
package de.jappshome.jcomm;

import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.Base64;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Pattern;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

/**
 * Signs outgoing requests for one caller. Thread-safe; share one instance per key.
 *
 * <p>Send the returned headers together with exactly the signed body. The key never
 * appears in {@link #toString()}, exceptions or logs.
 */
public final class JcommSigner {

    public static final String LABEL = "jcomm";
    public static final String TAG = "jcomm-v1";
    public static final String ALG = "hmac-sha256";
    public static final int MIN_KEY_BYTES = 32;

    private static final String COMPONENTS = "(\"@method\" \"@path\" \"@query\" \"content-digest\")";
    private static final Pattern SERVICE_ID = Pattern.compile("[a-z][a-z0-9-]{1,62}");
    private static final Pattern NONCE = Pattern.compile("[A-Za-z0-9_-]{22,64}");
    private static final SecureRandom RANDOM = new SecureRandom();

    private final String keyId;
    private final SecretKeySpec key;

    /** @param keyId the calling service id, for example {@code msr-velocity} */
    public JcommSigner(String keyId, byte[] key) {
        if (keyId == null || !SERVICE_ID.matcher(keyId).matches()) {
            throw new IllegalArgumentException("keyId must be a service id such as 'msr-velocity'");
        }
        if (key == null || key.length < MIN_KEY_BYTES) {
            throw new IllegalArgumentException("jcomm keys must be at least " + MIN_KEY_BYTES + " bytes");
        }
        this.keyId = keyId;
        this.key = new SecretKeySpec(key.clone(), "HmacSHA256");
    }

    /** Key given as base64url (the form stored in OpenBao and config files). */
    public static JcommSigner fromBase64Url(String keyId, String key) {
        byte[] raw;
        try {
            raw = Base64.getUrlDecoder().decode(key == null ? "" : key.trim());
        } catch (IllegalArgumentException exc) {
            throw new IllegalArgumentException("jcomm key is not base64url", null);
        }
        return new JcommSigner(keyId, raw);
    }

    public String keyId() {
        return keyId;
    }

    /** Headers for one request to {@code target} (only its raw path and query are signed). */
    public Map<String, String> sign(String method, URI target, byte[] body) {
        // crypto-contract: allow CC-CIPH-003 buffer filled by SecureRandom on the next line, fresh per request
        byte[] nonce = new byte[16];
        RANDOM.nextBytes(nonce);
        return sign(method, target.getRawPath(), target.getRawQuery(), body,
                    System.currentTimeMillis() / 1000L,
                    Base64.getUrlEncoder().withoutPadding().encodeToString(nonce));
    }

    /** Fixed time and nonce: for test vectors only. */
    public Map<String, String> sign(String method, String rawPath, String rawQuery, byte[] body,
                                    long created, String nonce) {
        if (nonce == null || !NONCE.matcher(nonce).matches()) {
            throw new IllegalArgumentException("nonce must be 22-64 base64url characters");
        }
        String path = rawPath == null || rawPath.isEmpty() ? "/" : rawPath;
        String query = "?" + (rawQuery == null ? "" : rawQuery);
        String digest = contentDigest(body);
        String params = COMPONENTS + ";created=" + created + ";nonce=\"" + nonce + "\";keyid=\""
            + keyId + "\";alg=\"" + ALG + "\";tag=\"" + TAG + "\"";
        String base = "\"@method\": " + ascii(method.toUpperCase(Locale.ROOT), "method") + "\n"
            + "\"@path\": " + ascii(path, "path") + "\n"
            + "\"@query\": " + ascii(query, "query") + "\n"
            + "\"content-digest\": " + digest + "\n"
            + "\"@signature-params\": " + params;
        Map<String, String> headers = new LinkedHashMap<>();
        headers.put("Content-Digest", digest);
        headers.put("Signature-Input", LABEL + "=" + params);
        headers.put("Signature", LABEL + "=:" + Base64.getEncoder().encodeToString(hmac(base)) + ":");
        return headers;
    }

    /** RFC 9530 Content-Digest (sha-256) of the body; an empty body is signed too. */
    public static String contentDigest(byte[] body) {
        try {
            byte[] hash = MessageDigest.getInstance("SHA-256").digest(body == null ? new byte[0] : body);
            return "sha-256=:" + Base64.getEncoder().encodeToString(hash) + ":";
        } catch (GeneralSecurityException exc) {
            throw new IllegalStateException("SHA-256 is not available", exc);
        }
    }

    private byte[] hmac(String base) {
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(key);
            return mac.doFinal(base.getBytes(StandardCharsets.US_ASCII));
        } catch (GeneralSecurityException exc) {
            throw new IllegalStateException("HmacSHA256 is not available", exc);
        }
    }

    private static String ascii(String value, String field) {
        for (int i = 0; i < value.length(); i++) {
            char ch = value.charAt(i);
            if (ch > 0x7e || ch < 0x20) {
                throw new IllegalArgumentException(field + " must be ASCII without line breaks");
            }
        }
        return value;
    }

    @Override
    public String toString() {
        return "JcommSigner[keyId=" + keyId + ", key=***]";
    }
}
