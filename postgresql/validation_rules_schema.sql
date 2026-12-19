-- Référentiel des règles approuvées par l'utilisateur (base genai_project).
-- Créé automatiquement au premier usage par backend/validation_rules.py.
-- La base métier analysée reste en lecture seule et n'est jamais modifiée.

CREATE TABLE IF NOT EXISTS validation_rules (
    id BIGSERIAL PRIMARY KEY,
    rule_id TEXT GENERATED ALWAYS AS ('USR-' || LPAD(id::TEXT, GREATEST(3, length(id::TEXT)), '0')) STORED UNIQUE,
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

-- Migration de la première version. Les trous de séquence peuvent avoir
-- permis un ancien id >= 1000. Conserver aussi ses trois chiffres historiques.
DO $migration$
DECLARE
    last_legacy bigint;
    formula text;
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_attrdef d
        JOIN pg_attribute a ON a.attrelid = d.adrelid AND a.attnum = d.adnum
        WHERE a.attrelid = 'validation_rules'::regclass AND a.attname = 'rule_id'
          AND a.attgenerated = 's'
          AND pg_get_expr(d.adbin, d.adrelid) ILIKE '%lpad%'
          AND pg_get_expr(d.adbin, d.adrelid) NOT ILIKE '%greatest%'
    ) THEN
        LOCK TABLE validation_rules IN ACCESS EXCLUSIVE MODE;
        SELECT COALESCE(MAX(id), 0) INTO last_legacy FROM validation_rules;
        formula := format($expr$
            'USR-' || LPAD(id::text, CASE WHEN id <= %s THEN 3
                ELSE GREATEST(3, length(id::text)) END, '0')
        $expr$, last_legacy);
        IF current_setting('server_version_num')::integer >= 170000 THEN
            EXECUTE 'ALTER TABLE validation_rules ALTER COLUMN rule_id SET EXPRESSION AS (' || formula || ')';
        ELSE
            -- Versions 12 à 16, sans CASCADE. Toute dépendance bloque la migration atomiquement.
            EXECUTE 'ALTER TABLE validation_rules DROP COLUMN rule_id, ADD COLUMN rule_id text '
                 || 'GENERATED ALWAYS AS (' || formula || ') STORED UNIQUE';
        END IF;
    END IF;
END
$migration$;
