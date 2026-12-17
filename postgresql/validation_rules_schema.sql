-- Référentiel des règles approuvées par l'utilisateur (base genai_project).
-- Créé automatiquement au premier usage par backend/validation_rules.py.
-- La base métier analysée reste en lecture seule et n'est jamais modifiée.

CREATE TABLE IF NOT EXISTS validation_rules (
    id BIGSERIAL PRIMARY KEY,
    rule_id TEXT GENERATED ALWAYS AS ('USR-' || LPAD(id::TEXT, 3, '0')) STORED UNIQUE,
    business_database TEXT NOT NULL,
    proposal_digest TEXT NOT NULL,
    template TEXT NOT NULL,
    schema_name TEXT NOT NULL,
    table_name TEXT NOT NULL,
    column_name TEXT NOT NULL,
    params JSONB NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('critical', 'error', 'warning')),
    description TEXT NOT NULL,
    approved_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (business_database, proposal_digest)
);
