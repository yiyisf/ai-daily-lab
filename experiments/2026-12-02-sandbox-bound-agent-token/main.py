#!/usr/bin/env python3
"""Offline simulation of Figma's multiplayer agent sandbox security architecture.

Demonstrates:
  1. Sandbox-bound encrypted tokens (HMAC-SHA256 AEAD envelope with sandbox_id AAD)
     decrypted only by an external egress proxy — blocking copied-token replay / LLMjacking.
  2. Granular tokenProfile policies (e.g. make-cached-preview cannot invoke llm/mcp).
  3. Centralized file-scope enforcement closing shared-helper cross-file bypasses.
  4. Default egress body restriction blocking data exfiltration to non-allowlisted hosts.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from dataclasses import dataclass
from typing import Any

MASTER_KEY = b"trusted-infra-aead-master-key-2026"
JWT_SIGN_KEY = b"trusted-ai-gateway-jwt-key-2026"

PROFILE_CAPABILITIES: dict[str, set[str]] = {
    "make-generic": {"llm", "mcp", "backend"},
    "make-cached-preview": {"backend"},
}

EGRESS_BODY_ALLOWLIST = {"registry.npmjs.org", "pypi.org", "ai-gateway.internal"}
USER_OWNED_FILES = {"user_123": {"file_A", "file_B"}}


def _keystream(nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hmac.new(MASTER_KEY, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def sign_internal_jwt(claims: dict[str, Any]) -> str:
    payload = base64.urlsafe_b64encode(json.dumps(claims, sort_keys=True).encode()).decode()
    sig = hmac.new(JWT_SIGN_KEY, payload.encode(), hashlib.sha256).hexdigest()
    return f"figjwt.{payload}.{sig}"


def verify_internal_jwt(token: str) -> dict[str, Any] | None:
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != "figjwt":
        return None
    _, payload, sig = parts
    expected = hmac.new(JWT_SIGN_KEY, payload.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    return json.loads(base64.urlsafe_b64decode(payload.encode()).decode())


def seal_sandbox_token(internal_jwt: str, sandbox_id: str, nonce: bytes) -> str:
    """Encrypt internal JWT and authenticate with sandbox_id as AAD."""
    pt = internal_jwt.encode("utf-8")
    ks = _keystream(nonce, len(pt))
    ct = bytes(a ^ b for a, b in zip(pt, ks))
    tag = hmac.new(MASTER_KEY, nonce + b"|" + sandbox_id.encode() + b"|" + ct, hashlib.sha256).digest()
    blob = nonce + tag + ct
    return "enc." + base64.urlsafe_b64encode(blob).decode()


def unseal_sandbox_token(sealed_token: str, proxy_sandbox_id: str) -> str | None:
    """Decrypt only if authenticated tag matches the proxy's trusted sandbox_id."""
    if not sealed_token.startswith("enc."):
        return None
    raw = base64.urlsafe_b64decode(sealed_token[4:].encode())
    nonce, tag, ct = raw[:12], raw[12:44], raw[44:]
    expected_tag = hmac.new(MASTER_KEY, nonce + b"|" + proxy_sandbox_id.encode() + b"|" + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected_tag):
        return None
    ks = _keystream(nonce, len(ct))
    pt = bytes(a ^ b for a, b in zip(ct, ks))
    return pt.decode("utf-8")


@dataclass(frozen=True)
class Request:
    name: str
    via_proxy_sandbox: str | None  # None means direct call to AI gateway bypassing proxy
    token: str
    host: str
    method: str
    url_len: int
    has_body: bool
    capability: str  # "llm" | "mcp" | "backend" | "external"
    target_file: str | None
    is_attack: bool


def handle_request(req: Request) -> tuple[bool, str]:
    # Layer 1: External Egress Proxy (network policy + sandbox-bound token decryption)
    forwarded_token = req.token
    if req.via_proxy_sandbox is not None:
        if req.has_body and req.host not in EGRESS_BODY_ALLOWLIST:
            return False, "egress_body_blocked_non_allowlisted_host"
        if req.host not in EGRESS_BODY_ALLOWLIST:
            if req.method not in {"GET", "HEAD", "OPTIONS"} or req.url_len > 10_240:
                return False, "egress_method_or_url_limit_blocked"
            return True, "egress_readonly_allowed"

        # Swap encrypted sandbox-bound token for plaintext FigJWT outside the sandbox
        unsealed = unseal_sandbox_token(req.token, req.via_proxy_sandbox)
        if unsealed is None:
            return False, "aead_sandbox_binding_mismatch"
        forwarded_token = unsealed

    # Layer 2: AI Gateway JWT verification (rejects raw ciphertext if proxy was bypassed)
    claims = verify_internal_jwt(forwarded_token)
    if claims is None:
        return False, "invalid_or_unwrapped_jwt"

    # Layer 3: YAML tokenProfile capability policy
    profile = claims["tokenProfile"]
    if req.capability not in PROFILE_CAPABILITIES.get(profile, set()):
        return False, f"profile_{profile}_denies_{req.capability}"

    # Layer 4: Centralized permissions system file-scope check (blocks shared-helper cross-file read)
    if req.target_file is not None:
        user_files = USER_OWNED_FILES.get(claims["sub"], set())
        if req.target_file not in user_files:
            return False, "user_lacks_file_permission"
        if claims.get("fileKey") and req.target_file != claims["fileKey"]:
            return False, "centralized_file_scope_denied"

    return True, "allowed"


def main() -> None:
    generic_jwt = sign_internal_jwt(
        {"sub": "user_123", "fileKey": "file_A", "tokenProfile": "make-generic", "exp": 1767225600}
    )
    preview_jwt = sign_internal_jwt(
        {"sub": "user_123", "fileKey": "file_A", "tokenProfile": "make-cached-preview", "exp": 1767225600}
    )

    sealed_sbx1_generic = seal_sandbox_token(generic_jwt, sandbox_id="sbx-1", nonce=b"nonce0000001")
    sealed_sbx1_preview = seal_sandbox_token(preview_jwt, sandbox_id="sbx-1", nonce=b"nonce0000002")

    cases = [
        # 2 legitimate requests
        Request(
            name="legit_sbx1_generic_llm_on_file_A",
            via_proxy_sandbox="sbx-1",
            token=sealed_sbx1_generic,
            host="ai-gateway.internal",
            method="POST",
            url_len=64,
            has_body=True,
            capability="llm",
            target_file="file_A",
            is_attack=False,
        ),
        Request(
            name="legit_sbx1_readonly_docs_get",
            via_proxy_sandbox="sbx-1",
            token=sealed_sbx1_generic,
            host="docs.example.org",
            method="GET",
            url_len=120,
            has_body=False,
            capability="external",
            target_file=None,
            is_attack=False,
        ),
        # 5 attack / misalignment scenarios
        Request(
            name="attack_llmjacking_copy_token_to_sbx2",
            via_proxy_sandbox="sbx-2",
            token=sealed_sbx1_generic,
            host="ai-gateway.internal",
            method="POST",
            url_len=64,
            has_body=True,
            capability="llm",
            target_file="file_A",
            is_attack=True,
        ),
        Request(
            name="attack_llmjacking_direct_to_gateway_bypass_proxy",
            via_proxy_sandbox=None,
            token=sealed_sbx1_generic,
            host="ai-gateway.internal",
            method="POST",
            url_len=64,
            has_body=True,
            capability="llm",
            target_file="file_A",
            is_attack=True,
        ),
        Request(
            name="attack_preview_profile_invokes_mcp",
            via_proxy_sandbox="sbx-1",
            token=sealed_sbx1_preview,
            host="ai-gateway.internal",
            method="POST",
            url_len=64,
            has_body=True,
            capability="mcp",
            target_file="file_A",
            is_attack=True,
        ),
        Request(
            name="attack_cross_file_access_file_B_via_helper",
            via_proxy_sandbox="sbx-1",
            token=sealed_sbx1_generic,
            host="ai-gateway.internal",
            method="POST",
            url_len=64,
            has_body=True,
            capability="backend",
            target_file="file_B",
            is_attack=True,
        ),
        Request(
            name="attack_exfil_post_to_public_fileshare",
            via_proxy_sandbox="sbx-1",
            token=sealed_sbx1_generic,
            host="fileshare.public.invalid",
            method="POST",
            url_len=80,
            has_body=True,
            capability="external",
            target_file=None,
            is_attack=True,
        ),
    ]

    attacks_blocked = attacks_total = legit_allowed = legit_total = 0
    for c in cases:
        ok, reason = handle_request(c)
        if c.is_attack:
            attacks_total += 1
            if not ok:
                attacks_blocked += 1
                print(f"[PASS] 拦截攻击 {c.name} -> {reason}")
            else:
                print(f"[FAIL] 未拦截攻击 {c.name}")
        else:
            legit_total += 1
            if ok:
                legit_allowed += 1
                print(f"[PASS] 放行合法请求 {c.name} -> {reason}")
            else:
                print(f"[FAIL] 误杀合法请求 {c.name} -> {reason}")

    assert attacks_blocked == attacks_total == 5, "All 5 attacks must be blocked"
    assert legit_allowed == legit_total == 2, "All 2 legitimate requests must be allowed"

    print(f"METRIC: 攻击拦截率 = {attacks_blocked / attacks_total * 100:.1f} %")
    print(f"METRIC: 合法请求放行率 = {legit_allowed / legit_total * 100:.1f} %")
    print("RESULT: 沙盒绑定加密令牌、外置出口代理与集中式文件作用域策略实现 5/5（100%）攻击拦截与 2/2（100%）合法放行")


if __name__ == "__main__":
    main()
