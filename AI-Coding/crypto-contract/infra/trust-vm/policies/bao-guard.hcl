# ============================================================================
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/crypto-contract / infra/trust-vm/policies/bao-guard.hcl
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 0.8.0
# Description: Read-only policy for bao_guard.py: metadata only, never a secret value.
# New in v0.3.0: Policies, mounts, audit list, raft peers, sanitized config, AppRole role settings, ACME flags.
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
# ============================================================================
# No path under secret/, transit/ or identity/, no role-id or secret-id reads.
# "sudo" on the two sys/ paths is required by OpenBao to read them at all.
path "sys/policies/acl"                { capabilities = ["list"] }
path "sys/policies/acl/*"              { capabilities = ["read"] }
path "sys/auth"                        { capabilities = ["read"] }
path "sys/mounts"                      { capabilities = ["read"] }
path "sys/audit"                       { capabilities = ["read", "sudo"] }
path "sys/config/state/sanitized"      { capabilities = ["read", "sudo"] }
path "sys/storage/raft/configuration"  { capabilities = ["read"] }
path "auth/approle/role"               { capabilities = ["list"] }
path "auth/approle/role/+"             { capabilities = ["read"] }
path "pki/config/acme"                 { capabilities = ["read"] }
path "pki_int/config/acme"             { capabilities = ["read"] }
