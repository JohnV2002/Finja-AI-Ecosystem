# ============================================================================
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/crypto-contract / infra/trust-vm/policies/admin.hcl
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 0.1.0
# Description: Day-to-day admin policy for the trust VM; replaces the root token.
# New in v0.1.0: Manage mounts, auth, policies, secrets, transit, PKI; audit devices read-only.
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
# ============================================================================
# Audit devices can be listed but not disabled or changed with this policy.
# A new root token needs 3 of 5 unseal shares (bao operator generate-root).

path "sys/mounts"              { capabilities = ["read"] }
path "sys/mounts/*"            { capabilities = ["create", "read", "update", "delete", "list", "sudo"] }
path "sys/auth"                { capabilities = ["read"] }
path "sys/auth/*"              { capabilities = ["create", "read", "update", "delete", "sudo"] }
path "auth/*"                  { capabilities = ["create", "read", "update", "delete", "list", "sudo"] }
path "sys/policies/acl"        { capabilities = ["list"] }
path "sys/policies/acl/*"      { capabilities = ["create", "read", "update", "delete", "list"] }
path "sys/audit"               { capabilities = ["read", "sudo"] }
path "sys/leases/*"            { capabilities = ["create", "read", "update", "delete", "list", "sudo"] }
path "sys/capabilities*"       { capabilities = ["create", "update"] }
path "sys/health"              { capabilities = ["read", "sudo"] }
path "sys/key-status"          { capabilities = ["read"] }
path "sys/rotate"              { capabilities = ["update", "sudo"] }
path "sys/storage/raft/snapshot"      { capabilities = ["read"] }
path "sys/storage/raft/configuration" { capabilities = ["read"] }
path "identity/*"              { capabilities = ["create", "read", "update", "delete", "list"] }

path "secret/*"                { capabilities = ["create", "read", "update", "delete", "list", "patch"] }
path "transit/*"               { capabilities = ["create", "read", "update", "delete", "list"] }
path "pki/*"                   { capabilities = ["create", "read", "update", "delete", "list", "sudo"] }
path "pki_int/*"               { capabilities = ["create", "read", "update", "delete", "list", "sudo"] }
