import hmac
import json
import os
import secrets
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path as FilePath
from typing import Annotated
from urllib.parse import urlencode

import asyncpg
import httpx
from cryptography.fernet import Fernet
from fastapi import Depends, FastAPI, Header, HTTPException, Path, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.config import DEFAULT_FRONTEND_ORIGIN, Settings
from app.crypto import (
    encrypt_token,
    hash_oauth_state,
    sign_demo_tenant_id,
    verify_demo_tenant_id,
)
from app.db import initialize_database
from app.hubspot import API_BASE_URL, export_contacts, request_json

DEMO_COOKIE_NAME = "hubspot_demo_session"
DEMO_COOKIE_MAX_AGE = 60 * 60 * 24
STATIC_DIR = FilePath(__file__).resolve().parent.parent / "static" / "dist"
FRONTEND_ORIGIN = os.getenv("FRONTEND_ORIGIN", DEFAULT_FRONTEND_ORIGIN).rstrip("/")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = Settings()
    if (
        settings.demo_mode
        and settings.hubspot_redirect_uri != "http://localhost:8000/oauth/callback"
    ):
        raise RuntimeError(
            "For the local demo, set HUBSPOT_REDIRECT_URI to "
            "http://localhost:8000/oauth/callback. Port 3000 serves React; "
            "FastAPI handles the OAuth callback on port 8000."
        )
    try:
        Fernet(settings.token_encryption_key.get_secret_value().encode("ascii"))
    except (ValueError, TypeError) as error:
        raise RuntimeError("TOKEN_ENCRYPTION_KEY must be a valid Fernet key.") from error

    pool = await asyncpg.create_pool(
        settings.database_url,
        min_size=1,
        max_size=settings.db_pool_max_size,
    )
    app.state.settings = settings
    app.state.pool = pool
    try:
        await initialize_database(pool)
        yield
    finally:
        await pool.close()


app = FastAPI(title="HubSpot contact integration", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        DEFAULT_FRONTEND_ORIGIN,
        FRONTEND_ORIGIN,
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount(
    "/assets",
    StaticFiles(directory=STATIC_DIR / "assets", check_dir=False),
    name="frontend-assets",
)


def demo_tenant_from_request(request: Request) -> str | None:
    settings: Settings = request.app.state.settings
    if not settings.demo_mode:
        return None
    return verify_demo_tenant_id(
        request.cookies.get(DEMO_COOKIE_NAME),
        settings.internal_api_key.get_secret_value(),
    )


def require_demo_mode(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    if not settings.demo_mode:
        raise HTTPException(status_code=404, detail="Demo mode is disabled.")
    return settings


def issue_demo_session(request: Request, response: Response, settings: Settings) -> str:
    tenant_id = demo_tenant_from_request(request)
    if tenant_id is not None:
        return tenant_id

    tenant_id = uuid.uuid4().hex
    cookie_value = sign_demo_tenant_id(
        tenant_id,
        settings.internal_api_key.get_secret_value(),
    )
    secure_cookie = (
        request.url.scheme == "https"
        or settings.frontend_origin.startswith("https://")
    )
    response.set_cookie(
        DEMO_COOKIE_NAME,
        cookie_value,
        max_age=DEMO_COOKIE_MAX_AGE,
        httponly=True,
        secure=secure_cookie,
        samesite="none" if secure_cookie else "lax",
        path="/",
    )
    return tenant_id


async def create_authorization_url(
    pool: asyncpg.Pool,
    settings: Settings,
    tenant_id: str,
) -> str:
    state = secrets.token_urlsafe(32)
    async with pool.acquire() as connection:
        await connection.execute(
            "DELETE FROM hubspot_oauth_states WHERE expires_at <= NOW()"
        )
        await connection.execute(
            """
            INSERT INTO hubspot_oauth_states (state_hash, tenant_id, expires_at)
            VALUES ($1, $2, $3)
            """,
            hash_oauth_state(state),
            tenant_id,
            datetime.now(timezone.utc) + timedelta(minutes=15),
        )

    query = urlencode(
        {
            "client_id": settings.hubspot_client_id,
            "redirect_uri": settings.hubspot_redirect_uri,
            "scope": settings.hubspot_scopes,
            "state": state,
        }
    )
    return f"https://app.hubspot.com/oauth/authorize?{query}"


@app.get("/demo", include_in_schema=False)
async def demo_page(request: Request) -> FileResponse:
    settings = require_demo_mode(request)
    response = FileResponse(STATIC_DIR / "index.html")
    issue_demo_session(request, response, settings)
    return response


@app.get("/demo/session", include_in_schema=False)
async def start_demo_session(request: Request, response: Response) -> dict[str, bool]:
    settings = require_demo_mode(request)
    issue_demo_session(request, response, settings)
    return {"ready": True}


@app.get("/demo/status", include_in_schema=False)
async def demo_status(request: Request) -> dict[str, str | bool]:
    require_demo_mode(request)
    tenant_id = demo_tenant_from_request(request)
    if tenant_id is None:
        raise HTTPException(status_code=400, detail="Demo session is missing. Reload the page.")

    async with request.app.state.pool.acquire() as connection:
        hub_id = await connection.fetchval(
            "SELECT hub_id FROM hubspot_connections WHERE tenant_id = $1",
            tenant_id,
        )
    return {"connected": hub_id is not None, "hub_id": hub_id or ""}


@app.post("/demo/connect", include_in_schema=False)
async def demo_connect(request: Request) -> dict[str, str]:
    settings = require_demo_mode(request)
    tenant_id = demo_tenant_from_request(request)
    if tenant_id is None:
        raise HTTPException(status_code=400, detail="Demo session is missing. Reload the page.")

    authorization_url = await create_authorization_url(
        request.app.state.pool,
        settings,
        tenant_id,
    )
    return {"authorization_url": authorization_url}


@app.post("/demo/sync", include_in_schema=False)
async def demo_sync(request: Request) -> dict[str, int]:
    require_demo_mode(request)
    tenant_id = demo_tenant_from_request(request)
    if tenant_id is None:
        raise HTTPException(status_code=400, detail="Demo session is missing. Reload the page.")
    try:
        count = await export_contacts(
            request.app.state.pool,
            tenant_id,
            request.app.state.settings,
        )
    except LookupError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except (httpx.RequestError, RuntimeError) as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    return {"contacts_synced": count}


@app.get("/demo/contacts", include_in_schema=False)
async def demo_contacts(request: Request) -> dict[str, list[dict[str, object]]]:
    require_demo_mode(request)
    tenant_id = demo_tenant_from_request(request)
    if tenant_id is None:
        raise HTTPException(status_code=400, detail="Demo session is missing. Reload the page.")

    async with request.app.state.pool.acquire() as connection:
        rows = await connection.fetch(
            """
            SELECT hubspot_id, properties, hubspot_created_at, hubspot_updated_at
            FROM hubspot_contacts
            WHERE tenant_id = $1
            ORDER BY hubspot_updated_at DESC NULLS LAST, hubspot_id
            LIMIT 100
            """,
            tenant_id,
        )
    contacts = []
    for row in rows:
        properties = row["properties"]
        if isinstance(properties, str):
            properties = json.loads(properties)
        contacts.append(
            {
                "hubspot_id": row["hubspot_id"],
                "properties": properties,
                "created_at": row["hubspot_created_at"],
                "updated_at": row["hubspot_updated_at"],
            }
        )
    return {"contacts": contacts}


async def require_internal_api_key(
    request: Request,
    supplied_key: Annotated[str | None, Header(alias="X-Internal-API-Key")] = None,
) -> None:
    expected_key = request.app.state.settings.internal_api_key.get_secret_value()
    if supplied_key is None or not hmac.compare_digest(supplied_key, expected_key):
        raise HTTPException(status_code=401, detail="Invalid internal API key.")


@app.get("/health")
async def health(request: Request) -> dict[str, str]:
    async with request.app.state.pool.acquire() as connection:
        await connection.execute("SELECT 1")
    return {"status": "ok"}


@app.post(
    "/integrations/hubspot/{tenant_id}/connect",
    dependencies=[Depends(require_internal_api_key)],
)
async def start_oauth(
    request: Request,
    tenant_id: Annotated[str, Path(min_length=1, max_length=128)],
) -> dict[str, str]:
    pool: asyncpg.Pool = request.app.state.pool
    settings: Settings = request.app.state.settings
    return {
        "authorization_url": await create_authorization_url(
            pool,
            settings,
            tenant_id,
        )
    }


@app.get("/oauth/callback", response_model=None)
async def oauth_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> dict[str, str] | RedirectResponse:
    if error or not code or not state:
        if request.app.state.settings.demo_mode and demo_tenant_from_request(request):
            frontend_origin = request.app.state.settings.frontend_origin.rstrip("/")
            return RedirectResponse(
                f"{frontend_origin}/?error=authorization_cancelled",
                status_code=303,
            )
        raise HTTPException(
            status_code=400,
            detail="HubSpot authorization was declined or did not complete.",
        )

    pool: asyncpg.Pool = request.app.state.pool
    settings: Settings = request.app.state.settings
    async with pool.acquire() as connection:
        tenant_id = await connection.fetchval(
            """
            DELETE FROM hubspot_oauth_states
            WHERE state_hash = $1 AND expires_at > NOW()
            RETURNING tenant_id
            """,
            hash_oauth_state(state),
        )
    if tenant_id is None:
        raise HTTPException(status_code=400, detail="OAuth state is invalid or expired.")

    async with httpx.AsyncClient(timeout=30) as client:
        try:
            tokens = await request_json(
                client,
                "POST",
                f"{API_BASE_URL}/oauth/v3/token",
                data={
                    "grant_type": "authorization_code",
                    "client_id": settings.hubspot_client_id,
                    "client_secret": settings.hubspot_client_secret.get_secret_value(),
                    "redirect_uri": settings.hubspot_redirect_uri,
                    "code": code,
                },
            )
        except (httpx.RequestError, RuntimeError) as error:
            raise HTTPException(
                status_code=502,
                detail="HubSpot token exchange failed.",
            ) from error

    hub_id = tokens.get("hub_id")
    if hub_id is None:
        raise HTTPException(
            status_code=502,
            detail="HubSpot token response did not contain an account ID.",
        )

    encryption_key = settings.token_encryption_key.get_secret_value()
    expires_at = datetime.now(timezone.utc) + timedelta(
        seconds=int(tokens["expires_in"])
    )
    token_scopes = tokens.get("scopes") or []
    scope_text = (
        " ".join(token_scopes)
        if isinstance(token_scopes, list)
        else str(token_scopes)
    )
    async with pool.acquire() as connection:
        try:
            saved_connection = await connection.fetchrow(
                """
                INSERT INTO hubspot_connections (
                    tenant_id, hub_id, access_token, refresh_token,
                    expires_at, scopes
                )
                VALUES ($1, $2, $3, $4, $5, $6)
                ON CONFLICT (tenant_id) DO UPDATE SET
                    hub_id = EXCLUDED.hub_id,
                    access_token = EXCLUDED.access_token,
                    refresh_token = EXCLUDED.refresh_token,
                    expires_at = EXCLUDED.expires_at,
                    scopes = EXCLUDED.scopes,
                    connected_at = NOW()
                WHERE hubspot_connections.hub_id = EXCLUDED.hub_id
                RETURNING tenant_id
                """,
                tenant_id,
                str(hub_id),
                encrypt_token(tokens["access_token"], encryption_key),
                encrypt_token(tokens["refresh_token"], encryption_key),
                expires_at,
                scope_text,
            )
        except asyncpg.UniqueViolationError as error:
            raise HTTPException(
                status_code=409,
                detail="This HubSpot account is already connected to another tenant.",
            ) from error
    if saved_connection is None:
        raise HTTPException(
            status_code=409,
            detail="This tenant is already connected to a different HubSpot account.",
        )

    if demo_tenant_from_request(request) == tenant_id:
        frontend_origin = settings.frontend_origin.rstrip("/")
        return RedirectResponse(f"{frontend_origin}/?connected=1", status_code=303)

    return {
        "status": "connected",
        "tenant_id": tenant_id,
        "hub_id": str(hub_id),
        "message": "HubSpot connected. You can close this page.",
    }


@app.post(
    "/integrations/hubspot/{tenant_id}/sync",
    dependencies=[Depends(require_internal_api_key)],
)
async def sync_contacts(
    request: Request,
    tenant_id: Annotated[str, Path(min_length=1, max_length=128)],
) -> dict[str, str | int]:
    try:
        count = await export_contacts(
            request.app.state.pool,
            tenant_id,
            request.app.state.settings,
        )
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (httpx.RequestError, RuntimeError) as error:
        raise HTTPException(status_code=502, detail=str(error)) from error

    return {"tenant_id": tenant_id, "contacts_synced": count}
