import hashlib
import hmac
import uuid

from cryptography.fernet import Fernet


def hash_oauth_state(state: str) -> str:
    return hashlib.sha256(state.encode("utf-8")).hexdigest()


def encrypt_token(token: str, key: str) -> str:
    return Fernet(key.encode("ascii")).encrypt(token.encode("utf-8")).decode("ascii")


def decrypt_token(token: str, key: str) -> str:
    return Fernet(key.encode("ascii")).decrypt(token.encode("ascii")).decode("utf-8")


def sign_demo_tenant_id(tenant_id: str, secret: str) -> str:
    signature = hmac.new(
        secret.encode("utf-8"),
        tenant_id.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{tenant_id}.{signature}"


def verify_demo_tenant_id(cookie_value: str | None, secret: str) -> str | None:
    if not cookie_value:
        return None

    tenant_id, separator, supplied_signature = cookie_value.partition(".")
    if not separator:
        return None
    try:
        uuid.UUID(hex=tenant_id)
    except ValueError:
        return None

    expected_cookie = sign_demo_tenant_id(tenant_id, secret)
    if not hmac.compare_digest(cookie_value, expected_cookie):
        return None
    return tenant_id
