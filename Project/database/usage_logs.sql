CREATE TABLE IF NOT EXISTS usage_logs (
    id BIGSERIAL PRIMARY KEY,

    team_id BIGINT NOT NULL
        REFERENCES teams(id),

    cache_entry_id BIGINT
        REFERENCES cache_entries(id)
        ON DELETE SET NULL,

    cache_hit BOOLEAN NOT NULL,

    prompt_tokens BIGINT NOT NULL DEFAULT 0,
    completion_tokens BIGINT NOT NULL DEFAULT 0,
    credits_charged BIGINT NOT NULL DEFAULT 0,

    latency_ms INTEGER NOT NULL,

    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,

    CHECK (prompt_tokens >= 0),
    CHECK (completion_tokens >= 0),
    CHECK (credits_charged >= 0)
);

CREATE INDEX IF NOT EXISTS idx_usage_logs_team_created
ON usage_logs(team_id, created_at);