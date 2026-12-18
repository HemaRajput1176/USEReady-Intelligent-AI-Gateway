"""Security helpers, SSRF validator, password hashing, SaaS session tokens, and BYOK SecretVault."""

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import ipaddress
import json
import secrets
import socket
from urllib.parse import urlparse
import uuid

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

API_KEY_HEADER = "Authorization"
REQUEST_ID_HEADER = "X-Request-ID"
CORRELATION_ID_HEADER = "X-Correlation-ID"

_METADATA_HOSTNAMES = frozenset(
    {
        "metadata.google.internal",
        "metadata.goog",
        "metadata",
        "instance-data",
        "instance-data.ec2.internal",
    }
)
_LOCAL_OLLAMA_HOSTNAMES = frozenset(
    {"localhost", "127.0.0.1", "::1", "host.docker.internal"}
)
_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")


def hash_api_key(raw_key: str, pepper: str = "") -> str:
    """Compute deterministic SHA-256 digest for virtual API key lookup."""
    material = f"{pepper}:{raw_key}".encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def verify_api_key_digest(raw_key: str, expected_digest: str, pepper: str = "") -> bool:
    """Constant-time verification of a raw API key against a stored digest."""
    computed = hash_api_key(raw_key, pepper=pepper)
    return hmac.compare_digest(computed, expected_digest)


def mask_api_key(raw_key: str) -> str:
    """Return a non-recoverable masked key preview (e.g. ugw_Ab12...xYz9)."""
    if len(raw_key) <= 10:
        return f"{raw_key[:3]}***"
    return f"{raw_key[:8]}...{raw_key[-4:]}"


def generate_virtual_api_key(prefix: str = "ugw_") -> tuple[str, str]:
    """Generate a high-entropy virtual API key and its masked display prefix."""
    raw_key = f"{prefix}{secrets.token_urlsafe(32)}"
    return raw_key, mask_api_key(raw_key)


def extract_bearer_token(authorization_header: str | None) -> str | None:
    """Parse Bearer token from Authorization header, returning None if absent."""
    if authorization_header is None:
        return None
    parts = authorization_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        return ""
    return parts[1].strip()


# ---------------------------------------------------------------------------
# Phase 12: Password hashing (scrypt), signed SaaS sessions, and SecretVault
# ---------------------------------------------------------------------------


def hash_password(password: str) -> str:
    """Hash a plaintext password using memory-hard stdlib scrypt with per-user random salt."""
    if not password or len(password) < 8:
        raise ValueError("Password must be at least 8 characters long.")
    salt = secrets.token_bytes(16)
    n_cost, r_block, p_parallel = 16384, 8, 1
    derived = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=n_cost, r=r_block, p=p_parallel, dklen=32
    )
    salt_b64 = base64.urlsafe_b64encode(salt).decode("ascii")
    dig_b64 = base64.urlsafe_b64encode(derived).decode("ascii")
    return f"scrypt${n_cost}${r_block}${p_parallel}${salt_b64}${dig_b64}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a password in constant time against a stored scrypt digest."""
    try:
        scheme, n_str, r_str, p_str, salt_b64, dig_b64 = stored_hash.split("$", 5)
        if scheme != "scrypt":
            return False
        salt = base64.urlsafe_b64decode(salt_b64.encode("ascii"))
        expected = base64.urlsafe_b64decode(dig_b64.encode("ascii"))
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n_str),
            r=int(r_str),
            p=int(p_str),
            dklen=len(expected),
        )
        return hmac.compare_digest(derived, expected)
    except Exception:
        return False


def _b64u_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64u_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode((encoded + padding).encode("ascii"))


def issue_session_token(
    *,
    user_id: str,
    email: str,
    is_platform_admin: bool,
    active_org_id: str | None,
    secret: str,
    ttl_minutes: int = 720,
) -> tuple[str, str, datetime]:
    """Issue a signed revocable SaaS user session token (usess_<payload>.<sig>)."""
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=max(5, ttl_minutes))
    jti = uuid.uuid4().hex
    payload = {
        "sub": user_id,
        "email": email,
        "adm": bool(is_platform_admin),
        "org": active_org_id,
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    encoded_payload = _b64u_encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    sig = hmac.new(
        secret.encode("utf-8"),
        encoded_payload.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return f"usess_{encoded_payload}.{_b64u_encode(sig)}", jti, expires_at


def verify_session_token(token: str, *, secret: str) -> dict[str, object] | None:
    """Verify HMAC signature and expiry of a SaaS user session token."""
    if not token.startswith("usess_") or "." not in token:
        return None
    body = token[len("usess_") :]
    try:
        encoded_payload, encoded_sig = body.split(".", 1)
        expected_sig = hmac.new(
            secret.encode("utf-8"),
            encoded_payload.encode("ascii"),
            hashlib.sha256,
        ).digest()
        provided_sig = _b64u_decode(encoded_sig)
        if not hmac.compare_digest(expected_sig, provided_sig):
            return None
        claims = json.loads(_b64u_decode(encoded_payload).decode("utf-8"))
        if not isinstance(claims, dict):
            return None
        exp = int(claims.get("exp", 0))
        if exp <= int(datetime.now(timezone.utc).timestamp()):
            return None
        return claims
    except Exception:
        return None


class SecretVault:
    """Authenticated AES-256-GCM encryption at rest for tenant BYOK credentials with HKDF & key rotation.

    Version 2 format: `vault:v2:<key_id>:<nonce_12B_b64u>:<ciphertext_and_tag_b64u>`
    Supports optional AAD binding (`organization_id:provider_slug`) and multi-key rotation,
    plus backward-compatible `vault:v1:` decryption for zero-downtime key migration.
    """

    def __init__(
        self,
        master_secret: str,
        *,
        key_id: str = "k1",
        previous_keys: dict[str, str] | None = None,
    ) -> None:
        if not master_secret:
            raise ValueError("Master encryption secret is required for SecretVault.")
        clean_key_id = (key_id or "k1").strip().replace(":", "_")
        if not clean_key_id:
            clean_key_id = "k1"
        self.active_key_id = clean_key_id
        self._secrets_by_id: dict[str, str] = {clean_key_id: master_secret}
        if previous_keys:
            for prev_id, prev_secret in previous_keys.items():
                pid = str(prev_id).strip().replace(":", "_")
                if pid and prev_secret and pid not in self._secrets_by_id:
                    self._secrets_by_id[pid] = str(prev_secret)

    @classmethod
    def from_settings(cls, settings: object) -> "SecretVault":
        return cls(
            getattr(settings, "effective_byok_encryption_key"),
            key_id=str(getattr(settings, "byok_encryption_key_id", "k1") or "k1"),
            previous_keys=dict(getattr(settings, "byok_previous_encryption_keys", {}) or {}),
        )

    @staticmethod
    def _derive_aes256_key(master_secret: str, key_id: str) -> bytes:
        hkdf = HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=b"useready-byok-aes256gcm-v2",
            info=f"byok-cred:{key_id}".encode("utf-8"),
        )
        return hkdf.derive(master_secret.encode("utf-8"))

    @staticmethod
    def _decrypt_v1(envelope: str, candidate_secret: str) -> str:
        prefix, version, nonce_b64, ct_b64, tag_b64 = envelope.split(":", 4)
        if prefix != "vault" or version != "v1":
            raise ValueError("Unsupported legacy vault v1 envelope.")
        nonce = _b64u_decode(nonce_b64)
        ciphertext = _b64u_decode(ct_b64)
        tag = _b64u_decode(tag_b64)
        root = hashlib.sha256(candidate_secret.encode("utf-8")).digest()
        enc_key = hmac.new(root, b"byok-enc-v1", hashlib.sha256).digest()
        mac_key = hmac.new(root, b"byok-mac-v1", hashlib.sha256).digest()
        expected_tag = hmac.new(
            mac_key, b"vault:v1:" + nonce + ciphertext, hashlib.sha256
        ).digest()
        if not hmac.compare_digest(expected_tag, tag):
            raise ValueError("SecretVault v1 integrity verification failed.")
        blocks: list[bytes] = []
        counter = 0
        generated = 0
        while generated < len(ciphertext):
            block = hmac.new(enc_key, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest()
            blocks.append(block)
            generated += len(block)
            counter += 1
        stream = b"".join(blocks)[: len(ciphertext)]
        return bytes(a ^ b for a, b in zip(ciphertext, stream)).decode("utf-8")

    @staticmethod
    def extract_key_id(envelope: str) -> str | None:
        if envelope.startswith("vault:v2:"):
            parts = envelope.split(":", 4)
            return parts[2] if len(parts) == 5 else None
        if envelope.startswith("vault:v1:"):
            return "v1-legacy"
        return None

    def needs_rotation(self, envelope: str) -> bool:
        if not envelope.startswith("vault:v2:"):
            return True
        return self.extract_key_id(envelope) != self.active_key_id

    def encrypt(self, plaintext: str, *, aad: str | None = None) -> str:
        if not plaintext:
            raise ValueError("Cannot encrypt empty secret.")
        raw = plaintext.encode("utf-8")
        nonce = secrets.token_bytes(12)
        aes_key = self._derive_aes256_key(
            self._secrets_by_id[self.active_key_id], self.active_key_id
        )
        aad_bytes = aad.encode("utf-8") if aad else None
        ct_and_tag = AESGCM(aes_key).encrypt(nonce, raw, aad_bytes)
        return (
            f"vault:v2:{self.active_key_id}:"
            f"{_b64u_encode(nonce)}:{_b64u_encode(ct_and_tag)}"
        )

    def decrypt(self, envelope: str, *, aad: str | None = None) -> str:
        if not envelope or not isinstance(envelope, str):
            raise ValueError("Missing secret envelope.")
        if envelope.startswith("vault:v2:"):
            try:
                prefix, version, key_id, nonce_b64, ct_b64 = envelope.split(":", 4)
                if prefix != "vault" or version != "v2":
                    raise ValueError("Invalid vault v2 envelope header.")
                master = self._secrets_by_id.get(key_id)
                if master is None:
                    raise ValueError(f"Unknown vault encryption key id '{key_id}'.")
                nonce = _b64u_decode(nonce_b64)
                if len(nonce) != 12:
                    raise ValueError("Invalid AES-GCM nonce length.")
                ct_and_tag = _b64u_decode(ct_b64)
                aes_key = self._derive_aes256_key(master, key_id)
                aad_bytes = aad.encode("utf-8") if aad else None
                plaintext = AESGCM(aes_key).decrypt(nonce, ct_and_tag, aad_bytes)
                return plaintext.decode("utf-8")
            except (InvalidTag, ValueError) as exc:
                raise ValueError("SecretVault AES-GCM authentication failed.") from exc
            except Exception as exc:
                raise ValueError("Unable to decrypt stored secret envelope.") from exc

        if envelope.startswith("vault:v1:"):
            for candidate_secret in self._secrets_by_id.values():
                try:
                    return self._decrypt_v1(envelope, candidate_secret)
                except ValueError:
                    continue
            raise ValueError("SecretVault v1 integrity verification failed.")

        raise ValueError("Unsupported vault envelope version.")

    def rotate_envelope(self, envelope: str, *, aad: str | None = None) -> str:
        """Decrypt an existing v1/older-key envelope and re-encrypt under active v2 key."""
        plaintext = self.decrypt(envelope, aad=aad)
        return self.encrypt(plaintext, aad=aad)


def _is_forbidden_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address, *, allow_local: bool) -> bool:
    if ip_obj.is_link_local or ip_obj.is_multicast or ip_obj.is_unspecified:
        return True
    if isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in _CGNAT_NET:
        return True
    if not allow_local and (ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_reserved):
        return True
    return False


def validate_outbound_url(
    url: str,
    *,
    allow_local: bool = False,
    resolve_dns: bool = False,
) -> tuple[bool, str | None]:
    """Validate an outbound provider URL against SSRF, metadata, private IPs, and unsafe schemes."""
    if not url or not isinstance(url, str):
        return False, "Provider base_url is required."

    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return False, "Provider base_url is malformed."

    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return False, "Provider base_url must use a valid http or https URL."
    if parsed.username or parsed.password:
        return False, "Embedded credentials in provider URLs are forbidden."

    try:
        port = parsed.port
        if port is not None and not (1 <= port <= 65535):
            return False, "Provider base_url port is out of valid range."
    except ValueError:
        return False, "Provider base_url contains an invalid port."

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        return False, "Provider base_url hostname is missing."

    if hostname in _METADATA_HOSTNAMES or hostname.endswith(".internal") and not (
        allow_local and hostname == "host.docker.internal"
    ):
        return False, "Access to internal cloud metadata hostnames is blocked by SSRF policy."

    if not allow_local:
        if parsed.scheme != "https":
            return False, "Hosted providers must use HTTPS endpoints."
        if hostname in _LOCAL_OLLAMA_HOSTNAMES or hostname.endswith(".localhost"):
            return False, "Hosted providers cannot target localhost or loopback addresses."

    try:
        ip_obj = ipaddress.ip_address(hostname)
    except ValueError:
        ip_obj = None

    if ip_obj is not None:
        if _is_forbidden_ip(ip_obj, allow_local=allow_local):
            return False, "Target IP address is blocked by SSRF network policy."
        return True, None

    if resolve_dns:
        try:
            addr_infos = socket.getaddrinfo(hostname, port or 443, type=socket.SOCK_STREAM)
        except OSError:
            return True, None
        for info in addr_infos:
            resolved_ip_raw = info[4][0].split("%", 1)[0]
            try:
                resolved_ip = ipaddress.ip_address(resolved_ip_raw)
            except ValueError:
                continue
            if _is_forbidden_ip(resolved_ip, allow_local=allow_local):
                return False, "Provider hostname resolves to a restricted private or metadata IP."

    return True, None
