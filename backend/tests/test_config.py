import unittest

from pydantic import ValidationError

from app.config import Settings


class ConfigTests(unittest.TestCase):
    def make_settings(self, redirect_uri: str) -> Settings:
        return Settings(
            database_url="postgresql://postgres:password@127.0.0.1:5432/events",
            hubspot_client_id="client-id",
            hubspot_client_secret="client-secret",
            hubspot_redirect_uri=redirect_uri,
            frontend_origin="http://localhost:3000",
            internal_api_key="internal-key",
            token_encryption_key="MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA=",
            demo_mode=True,
        )

    def test_accepts_local_demo_callback(self) -> None:
        settings = self.make_settings("http://localhost:8000/oauth/callback")
        self.assertEqual(
            settings.hubspot_redirect_uri,
            "http://localhost:8000/oauth/callback",
        )

    def test_accepts_deployed_https_callback(self) -> None:
        settings = self.make_settings(
            "https://hubspot-integration-api.onrender.com/oauth/callback"
        )
        self.assertEqual(
            settings.hubspot_redirect_uri,
            "https://hubspot-integration-api.onrender.com/oauth/callback",
        )

    def test_rejects_relative_redirect_uri(self) -> None:
        with self.assertRaises(ValidationError):
            self.make_settings("/oauth/callback")

    def test_accepts_frontend_origin_from_settings(self) -> None:
        settings = self.make_settings("http://localhost:8000/oauth/callback")
        self.assertEqual(settings.frontend_origin, "http://localhost:3000")

    def test_rejects_frontend_origin_with_path(self) -> None:
        with self.assertRaises(ValidationError):
            Settings(
                database_url="postgresql://postgres:password@127.0.0.1:5432/events",
                hubspot_client_id="client-id",
                hubspot_client_secret="client-secret",
                hubspot_redirect_uri="http://localhost:8000/oauth/callback",
                frontend_origin="https://example.com/app",
                internal_api_key="internal-key",
                token_encryption_key="MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA=",
            )


if __name__ == "__main__":
    unittest.main()
