CREATE TABLE IF NOT EXISTS teams (
    id BIGSERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL UNIQUE,
    api_key_hash TEXT NOT NULL UNIQUE,

    daily_token_quota BIGINT NOT NULL DEFAULT 100000
        CHECK (daily_token_quota > 0),

    reserved_tokens BIGINT NOT NULL DEFAULT 0
        CHECK (reserved_tokens >= 0),

    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);