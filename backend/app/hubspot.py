import asyncio
import json
from datetime import datetime, timedelta
from typing import Any

import asyncpg
import httpx

from app.config import Settings
from app.crypto import decrypt_token, encrypt_token

API_BASE_URL = "https://api.hubapi.com"
PROPERTY_BATCH_SIZE = 100
PAGE_SIZE = 100
MAX_RETRIES = 5


def parse_hubspot_datetime(value: str | None) -> datetime | None:
    if value is None:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


async def request_json(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    **kwargs: Any,
) -> dict[str, Any]:
    for attempt in range(MAX_RETRIES + 1):
        response = await client.request(method, url, **kwargs)
        if response.is_success:
            return response.json()

        if response.status_code != 429 and response.status_code < 500:
            raise RuntimeError(f"HubSpot API returned HTTP {response.status_code}.")
        if attempt == MAX_RETRIES:
            raise RuntimeError(f"HubSpot API returned HTTP {response.status_code} after retries.")

        retry_after = response.headers.get("Retry-After")
        try:
            wait_seconds = float(retry_after) if retry_after else 2**attempt
        except ValueError:
            wait_seconds = 2**attempt
        await asyncio.sleep(min(wait_seconds, 60))

    raise RuntimeError("HubSpot API request did not complete.")


async def get_access_token(
    pool: asyncpg.Pool,
    tenant_id: str,
    settings: Settings,
) -> str:
    async with pool.acquire() as connection:
        async with connection.transaction():
            row = await connection.fetchrow(
                """
                SELECT access_token, refresh_token, expires_at
                FROM hubspot_connections
                WHERE tenant_id = $1
                FOR UPDATE
                """,
                tenant_id,
            )
            if row is None:
                raise LookupError("This tenant has not connected a HubSpot account.")

            encryption_key = settings.token_encryption_key.get_secret_value()
            if (row["expires_at"] - datetime.now(row["expires_at"].tzinfo)).total_seconds() > 120:
                return decrypt_token(row["access_token"], encryption_key)

            refresh_token = decrypt_token(row["refresh_token"], encryption_key)
            async with httpx.AsyncClient(timeout=30) as client:
                tokens = await request_json(
                    client,
                    "POST",
                    f"{API_BASE_URL}/oauth/v3/token",
                    data={
                        "grant_type": "refresh_token",
                        "client_id": settings.hubspot_client_id,
                        "client_secret": settings.hubspot_client_secret.get_secret_value(),
                        "refresh_token": refresh_token,
                    },
                )

            new_refresh_token = tokens.get("refresh_token", refresh_token)
            expires_at = datetime.now(row["expires_at"].tzinfo) + timedelta(
                seconds=int(tokens["expires_in"])
            )
            await connection.execute(
                """
                UPDATE hubspot_connections
                SET access_token = $2, refresh_token = $3, expires_at = $4
                WHERE tenant_id = $1
                """,
                tenant_id,
                encrypt_token(tokens["access_token"], encryption_key),
                encrypt_token(new_refresh_token, encryption_key),
                expires_at,
            )
            return tokens["access_token"]


async def export_contacts(
    pool: asyncpg.Pool,
    tenant_id: str,
    settings: Settings,
) -> int:
    access_token = await get_access_token(pool, tenant_id, settings)
    headers = {"Authorization": f"Bearer {access_token}"}
    async with httpx.AsyncClient(timeout=30, headers=headers) as client:
        property_data = await request_json(
            client,
            "GET",
            f"{API_BASE_URL}/crm/v3/properties/contacts",
            params={"archived": "false"},
        )
        property_names = [item["name"] for item in property_data["results"]]
        after: str | None = None
        exported = 0

        while True:
            params: dict[str, str | int] = {"limit": PAGE_SIZE}
            if after is not None:
                params["after"] = after
            page = await request_json(
                client,
                "GET",
                f"{API_BASE_URL}/crm/v3/objects/contacts",
                params=params,
            )
            contacts = {
                item["id"]: {
                    "hubspot_id": item["id"],
                    "properties": dict(item.get("properties") or {}),
                    "created_at": parse_hubspot_datetime(item.get("createdAt")),
                    "updated_at": parse_hubspot_datetime(item.get("updatedAt")),
                    "archived": item.get("archived", False),
                }
                for item in page["results"]
            }
            ids = list(contacts)

            for offset in range(0, len(property_names), PROPERTY_BATCH_SIZE):
                if not ids:
                    break
                property_batch = property_names[offset : offset + PROPERTY_BATCH_SIZE]
                result = await request_json(
                    client,
                    "POST",
                    f"{API_BASE_URL}/crm/v3/objects/contacts/batch/read",
                    json={
                        "inputs": [{"id": contact_id} for contact_id in ids],
                        "properties": property_batch,
                    },
                )
                for contact in result["results"]:
                    if contact["id"] in contacts:
                        contacts[contact["id"]]["properties"].update(
                            contact.get("properties") or {}
                        )

            rows = [
                (
                    tenant_id,
                    contact["hubspot_id"],
                    json.dumps(contact["properties"]),
                    contact["created_at"],
                    contact["updated_at"],
                    contact["archived"],
                )
                for contact in contacts.values()
            ]
            if rows:
                async with pool.acquire() as connection:
                    await connection.executemany(
                        """
                        INSERT INTO hubspot_contacts (
                            tenant_id, hubspot_id, properties,
                            hubspot_created_at, hubspot_updated_at, archived
                        )
                        VALUES ($1, $2, $3::jsonb, $4, $5, $6)
                        ON CONFLICT (tenant_id, hubspot_id) DO UPDATE SET
                            properties = EXCLUDED.properties,
                            hubspot_created_at = EXCLUDED.hubspot_created_at,
                            hubspot_updated_at = EXCLUDED.hubspot_updated_at,
                            archived = EXCLUDED.archived,
                            synced_at = NOW()
                        """,
                        rows,
                    )

            exported += len(contacts)
            next_page = page.get("paging", {}).get("next", {})
            after = next_page.get("after")
            if after is None:
                return exported
