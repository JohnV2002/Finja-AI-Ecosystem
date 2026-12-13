"""
======================================================================
                         jcrypto (Crypto Contract)
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  tests / test_jcrypto.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.2.0
  Description: Behaviour and tamper tests for the jcrypto runtime.

  New in v0.1.0:
    - Envelope, rotation, hybrid sealing, signatures, passwords, MACs, tokens

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from __future__ import annotations

import unittest

import jcrypto
from jcrypto import envelope, mac, tokens
from jcrypto.errors import (
    DecryptionError,
    FormatError,
    KeyMaterialError,
    KeyNotFoundError,
    PolicyError,
    SignatureError,
)
from jcrypto.keys import EnvKeySource, StaticKeySource, encode_key, new_key


def flip(blob: bytes, index: int) -> bytes:
    data = bytearray(blob)
    data[index] ^= 0x01
    return bytes(data)


class Envelope(unittest.TestCase):
    def setUp(self) -> None:
        self.keys = StaticKeySource.generate("k1")

    def test_roundtrip_bytes_and_text(self) -> None:
        blob = jcrypto.encrypt(b"kunde@example.org", keys=self.keys, context="customers.email:1")
        self.assertEqual(jcrypto.decrypt(blob, keys=self.keys, context="customers.email:1"), b"kunde@example.org")
        token = jcrypto.encrypt_text("Grüße", keys=self.keys, context="c")
        self.assertTrue(envelope.is_encrypted_text(token))
        self.assertEqual(jcrypto.decrypt_text(token, keys=self.keys, context="c"), "Grüße")

    def test_every_encryption_is_unique(self) -> None:
        a = jcrypto.encrypt(b"same", keys=self.keys)
        b = jcrypto.encrypt(b"same", keys=self.keys)
        self.assertNotEqual(a, b)

    def test_wrong_context_fails(self) -> None:
        blob = jcrypto.encrypt(b"x", keys=self.keys, context="customers.email:1")
        with self.assertRaises(DecryptionError):
            jcrypto.decrypt(blob, keys=self.keys, context="customers.email:2")

    def test_any_bit_flip_is_detected(self) -> None:
        blob = jcrypto.encrypt(b"secret payload", keys=self.keys)
        for index in range(len(blob)):
            with self.subTest(index=index), self.assertRaises((DecryptionError, FormatError, KeyNotFoundError)):
                jcrypto.decrypt(flip(blob, index), keys=self.keys)

    def test_truncated_and_foreign_input(self) -> None:
        blob = jcrypto.encrypt(b"x", keys=self.keys)
        for bad in (b"", b"JC", blob[:20], b"XX" + blob[2:], "not bytes"):
            with self.subTest(bad=bad[:4]), self.assertRaises(FormatError):
                jcrypto.decrypt(bad, keys=self.keys)  # type: ignore[arg-type]

    def test_wrong_key_fails(self) -> None:
        blob = jcrypto.encrypt(b"x", keys=self.keys)
        other = StaticKeySource({"k1": new_key()}, "k1")
        with self.assertRaises(DecryptionError):
            jcrypto.decrypt(blob, keys=other)

    def test_unknown_key_id(self) -> None:
        blob = jcrypto.encrypt(b"x", keys=self.keys)
        with self.assertRaises(KeyNotFoundError):
            jcrypto.decrypt(blob, keys=StaticKeySource.generate("k2"))

    def test_rotation_rewrap_keeps_ciphertext(self) -> None:
        old = self.keys.get_key("k1")
        blob = jcrypto.encrypt(b"rotate me", keys=self.keys, context="ctx")
        rotated = StaticKeySource({"k1": old, "k2": new_key()}, "k2")
        self.assertTrue(envelope.needs_rewrap(blob, keys=rotated))
        rewrapped = jcrypto.rewrap(blob, keys=rotated, context="ctx")
        self.assertEqual(envelope.key_id_of(rewrapped), "k2")
        self.assertEqual(blob[-30:], rewrapped[-30:])  # payload untouched
        only_new = StaticKeySource({"k2": rotated.get_key("k2")}, "k2")
        self.assertEqual(jcrypto.decrypt(rewrapped, keys=only_new, context="ctx"), b"rotate me")

    def test_rewrap_refuses_tampered_payload(self) -> None:
        blob = jcrypto.encrypt(b"rotate me", keys=self.keys)
        with self.assertRaises(DecryptionError):
            jcrypto.rewrap(flip(blob, len(blob) - 1), keys=self.keys)

    def test_plaintext_limit(self) -> None:
        with self.assertRaises(PolicyError):
            jcrypto.encrypt(b"\0" * (64 * 1024 * 1024 + 1), keys=self.keys)


class Keys(unittest.TestCase):
    def test_env_source(self) -> None:
        k1, k2 = new_key(), new_key()
        env = {"JCRYPTO_KEK_2026_11": encode_key(k1), "JCRYPTO_KEK_2026_12": encode_key(k2),
               "JCRYPTO_KEK_CURRENT": "2026-12", "OTHER": "x"}
        source = EnvKeySource.from_env(env)
        self.assertEqual(source.current_key_id(), "2026-12")
        self.assertEqual(source.get_key("2026-11"), k1)

    def test_env_source_rejects_missing_or_bad(self) -> None:
        with self.assertRaises(KeyMaterialError):
            EnvKeySource.from_env({})
        with self.assertRaises(KeyMaterialError):
            EnvKeySource.from_env({"JCRYPTO_KEK_A": "short", "JCRYPTO_KEK_CURRENT": "a"})
        with self.assertRaises(KeyNotFoundError):
            EnvKeySource.from_env({"JCRYPTO_KEK_A": encode_key(new_key()), "JCRYPTO_KEK_CURRENT": "b"})

    def test_repr_hides_key_material(self) -> None:
        key = new_key()
        source = StaticKeySource({"k1": key}, "k1")
        self.assertNotIn(encode_key(key), repr(source))
        self.assertNotIn(key.hex(), repr(source))

    def test_bad_key_ids(self) -> None:
        for bad in ("", "UPPER", "with space", "x" * 33):
            with self.subTest(bad=bad), self.assertRaises(KeyMaterialError):
                StaticKeySource({bad: new_key()}, bad)


class Hybrid(unittest.TestCase):
    def setUp(self) -> None:
        self.private = jcrypto.HybridPrivateKey.generate()
        self.public = self.private.public_key()

    def test_seal_open(self) -> None:
        blob = jcrypto.seal(b"backup key", self.public, context="backup:2026-12")
        self.assertEqual(jcrypto.open_sealed(blob, self.private, context="backup:2026-12"), b"backup key")

    def test_wrong_recipient_or_context(self) -> None:
        blob = jcrypto.seal(b"x", self.public, context="a")
        with self.assertRaises(DecryptionError):
            jcrypto.open_sealed(blob, jcrypto.HybridPrivateKey.generate(), context="a")
        with self.assertRaises(DecryptionError):
            jcrypto.open_sealed(blob, self.private, context="b")

    def test_tamper_in_each_component(self) -> None:
        blob = jcrypto.seal(b"payload", self.public)
        for index in (4, 20, 40, 600, 1100, 1125, len(blob) - 1):  # eph key, KEM ct, nonce, body
            with self.subTest(index=index), self.assertRaises(DecryptionError):
                jcrypto.open_sealed(flip(blob, index), self.private)

    def test_key_serialization(self) -> None:
        restored = jcrypto.HybridPrivateKey.from_bytes(self.private.to_bytes())
        public = jcrypto.HybridPublicKey.from_text(self.public.to_text())
        blob = jcrypto.seal(b"x", public)
        self.assertEqual(jcrypto.open_sealed(blob, restored), b"x")
        self.assertEqual(public.fingerprint(), self.public.fingerprint())
        with self.assertRaises(FormatError):
            jcrypto.HybridPublicKey.from_bytes(self.private.to_bytes())

    def test_repr_hides_private_key(self) -> None:
        self.assertNotIn(self.private.to_bytes().hex()[8:40], repr(self.private))


class Signing(unittest.TestCase):
    def setUp(self) -> None:
        self.key = jcrypto.SigningKey.generate()
        self.verify = self.key.verify_key()

    def test_sign_verify(self) -> None:
        signature = self.key.sign(b"release 0.1.0", context="release")
        self.verify.verify(signature, b"release 0.1.0", context="release")
        self.assertTrue(self.verify.is_valid(signature, b"release 0.1.0", context="release"))

    def test_context_and_message_are_bound(self) -> None:
        signature = self.key.sign(b"m", context="release")
        self.assertFalse(self.verify.is_valid(signature, b"m", context="token"))
        self.assertFalse(self.verify.is_valid(signature, b"M", context="release"))

    def test_both_halves_must_verify(self) -> None:
        signature = self.key.sign(b"m")
        with self.assertRaises(SignatureError):
            self.verify.verify(flip(signature, 10), b"m")  # Ed25519 half
        with self.assertRaises(SignatureError):
            self.verify.verify(flip(signature, 200), b"m")  # ML-DSA half
        other = jcrypto.SigningKey.generate().sign(b"m")
        spliced = signature[:4 + 64] + other[4 + 64:]
        with self.assertRaises(SignatureError):
            self.verify.verify(spliced, b"m")

    def test_key_roundtrip(self) -> None:
        restored = jcrypto.SigningKey.from_bytes(self.key.to_bytes())
        verify = jcrypto.VerifyKey.from_text(self.verify.to_text())
        verify.verify(restored.sign(b"m"), b"m")


class Passwords(unittest.TestCase):
    def test_hash_verify(self) -> None:
        stored = jcrypto.hash_password("correct horse battery staple")
        self.assertTrue(stored.startswith("$argon2id$"))
        self.assertTrue(jcrypto.verify_password(stored, "correct horse battery staple"))
        self.assertFalse(jcrypto.verify_password(stored, "wrong"))
        self.assertFalse(jcrypto.needs_rehash(stored))

    def test_weak_parameters_need_rehash(self) -> None:
        from argon2 import PasswordHasher

        old = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1).hash("pw")
        self.assertTrue(jcrypto.needs_rehash(old))
        self.assertTrue(jcrypto.verify_password(old, "pw"))

    def test_bad_input(self) -> None:
        with self.assertRaises(PolicyError):
            jcrypto.hash_password("")
        with self.assertRaises(FormatError):
            jcrypto.verify_password("plain-md5-hash", "pw")


class Macs(unittest.TestCase):
    def test_mac_and_verify(self) -> None:
        key = new_key()
        tag = mac.mac(key, b"m", context="webhook")
        self.assertTrue(mac.verify_mac(key, b"m", tag, context="webhook"))
        self.assertFalse(mac.verify_mac(key, b"m", tag, context="other"))
        with self.assertRaises(KeyMaterialError):
            mac.mac(b"short", b"m")

    def test_blind_index_normalizes(self) -> None:
        key = new_key()
        a = mac.blind_index(key, " Kunde@Example.org ", context="customers.email")
        b = mac.blind_index(key, "kunde@example.org", context="customers.email")
        c = mac.blind_index(key, "kunde@example.org", context="suppliers.email")
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)
        self.assertEqual(len(a), 64)

    def test_digest_rejects_weak(self) -> None:
        self.assertEqual(len(mac.digest(b"x")), 48)
        for weak in ("md5", "sha1"):
            with self.subTest(weak=weak), self.assertRaises(PolicyError):
                mac.digest(b"x", weak)


class Tokens(unittest.TestCase):
    def test_sizes_and_policy(self) -> None:
        self.assertEqual(len(tokens.token_bytes()), 32)
        self.assertEqual(len(tokens.token_hex(16)), 32)
        with self.assertRaises(PolicyError):
            tokens.token_bytes(8)

    def test_generated_password(self) -> None:
        password = tokens.generate_password()
        self.assertEqual(len(password), 32)
        self.assertNotEqual(password, tokens.generate_password())
        with self.assertRaises(PolicyError):
            tokens.generate_password(8)


if __name__ == "__main__":
    unittest.main()
