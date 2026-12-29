import asyncpg


SCHEMA = """
CREATE TABLE IF NOT EXISTS hubspot_oauth_states (
    state_hash TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS hubspot_connections (
    tenant_id TEXT PRIMARY KEY,
    hub_id TEXT NOT NULL UNIQUE,
    access_token TEXT NOT NULL,
    refresh_token TEXT NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    scopes TEXT NOT NULL,
    connected_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS hubspot_contacts (
    tenant_id TEXT NOT NULL REFERENCES hubspot_connections(tenant_id) ON DELETE CASCADE,
    hubspot_id TEXT NOT NULL,
    properties JSONB NOT NULL,
    hubspot_created_at TIMESTAMPTZ,
    hubspot_updated_at TIMESTAMPTZ,
    archived BOOLEAN NOT NULL DEFAULT FALSE,
    synced_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, hubspot_id)
);

CREATE INDEX IF NOT EXISTS hubspot_contacts_tenant_updated_idx
    ON hubspot_contacts (tenant_id, hubspot_updated_at);
"""


async def initialize_database(pool: asyncpg.Pool) -> None:
    async with pool.acquire() as connection:
        await connection.execute(SCHEMA)
