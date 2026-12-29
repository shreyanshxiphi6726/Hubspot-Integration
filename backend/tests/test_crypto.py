import unittest

from cryptography.fernet import Fernet

from app.crypto import (
    decrypt_token,
    encrypt_token,
    hash_oauth_state,
    sign_demo_tenant_id,
    verify_demo_tenant_id,
)


class CryptoTests(unittest.TestCase):
    def test_tokens_are_encrypted_and_round_trip(self) -> None:
        key = Fernet.generate_key().decode("ascii")
        access_token = "hubspot-token-value"

        encrypted = encrypt_token(access_token, key)

        self.assertNotIn(access_token, encrypted)
        self.assertEqual(decrypt_token(encrypted, key), access_token)

    def test_oauth_state_is_hashed_deterministically(self) -> None:
        state = "one-time-state"

        self.assertEqual(hash_oauth_state(state), hash_oauth_state(state))
        self.assertNotEqual(hash_oauth_state(state), state)

    def test_demo_session_cookie_detects_tampering(self) -> None:
        tenant_id = "2021f1f16e6744f5b5fbe815fc48a62d"
        secret = "demo-secret"
        cookie = sign_demo_tenant_id(tenant_id, secret)

        self.assertEqual(verify_demo_tenant_id(cookie, secret), tenant_id)
        self.assertIsNone(verify_demo_tenant_id(cookie + "x", secret))
        self.assertIsNone(verify_demo_tenant_id("not-a-cookie", secret))


if __name__ == "__main__":
    unittest.main()
