"""Structured validation rules, saved only after an explicit user approval.

A model can only *propose* a rule: a template name plus a few parameters.
Python validates the proposal against the inspected schema, previews it on the
business database (read-only), and the Streamlit interface shows the preview.
Saving requires an `Approval` built from the exact proposal digest when the
user clicks the approval button. Nothing here runs SQL written by a model:
each template is a fixed query; table and column names are SQL identifiers
checked against real metadata, values and patterns are bind parameters.

Approved rules are stored in the application database (`genai_project`,
`DB_*` in .env), never in the analysed business database.
"""

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

from backend.tools.quality_checks import SCHEMA, Rule

PRIMARY_KEYS = {
    "customers": "customer_id",
    "products": "product_id",
    "orders": "order_id",
    "order_items": "order_item_id",
    "payments": "payment_id",
    "refunds": "refund_id",
}
SEVERITIES = ("critical", "error", "warning")
MAX_VALUES = 50
MAX_VALUE_LENGTH = 100
MAX_PATTERN_LENGTH = 200
MAX_DESCRIPTION_LENGTH = 200
TEXT_TYPES = ("text", "character varying", "character")

TEMPLATES = {
    "allowed_values": {
        "label": "Valeurs autorisées",
        "params": ("values",),
        "query": """
            SELECT {key}::text,
                   CASE WHEN {column}::text = ANY(%(values)s) THEN 'ok' ELSE 'fail' END,
                   CASE WHEN {column} IS NULL THEN 'NULL'
                        WHEN NOT {column}::text = ANY(%(values)s) THEN {column}::text END
            FROM {s}.{table}
        """,
    },
    "not_blank": {
        "label": "Valeur présente et non vide",
        "params": (),
        "query": """
            SELECT {key}::text,
                   CASE WHEN NULLIF(BTRIM({column}::text), '') IS NULL THEN 'fail' ELSE 'ok' END,
                   CASE WHEN {column} IS NULL THEN 'NULL'
                        WHEN BTRIM({column}::text) = '' THEN 'vide' END
            FROM {s}.{table}
        """,
    },
    "regex_format": {
        "label": "Format (expression régulière PostgreSQL, sensible à la casse)",
        "params": ("pattern",),
        "text_only": True,
        "query": """
            SELECT {key}::text,
                   CASE WHEN {column} ~ %(pattern)s THEN 'ok' ELSE 'fail' END,
                   CASE WHEN {column} IS NULL THEN 'NULL'
                        WHEN {column} !~ %(pattern)s THEN {column} END
            FROM {s}.{table}
        """,
    },
    "unique_normalized": {
        "label": "Unicité après LOWER(BTRIM(...))",
        "params": (),
        "text_only": True,
        "query": """
            SELECT {key}::text,
                   CASE WHEN COUNT(*) OVER (PARTITION BY LOWER(BTRIM({column}))) > 1
                        THEN 'fail' ELSE 'ok' END,
                   CASE WHEN COUNT(*) OVER (PARTITION BY LOWER(BTRIM({column}))) > 1
                        THEN LOWER(BTRIM({column})) END
            FROM {s}.{table}
            WHERE NULLIF(BTRIM({column}), '') IS NOT NULL
        """,
    },
}
PROPOSAL_FIELDS = {"template", "column", "values", "pattern", "severity", "description"}

SCHEMA_SQL = Path(__file__).resolve().parent.parent / "postgresql" / "validation_rules_schema.sql"


class ApprovalError(Exception):
    """Raised when a save is attempted without a matching user approval."""


@dataclass(frozen=True)
class Approval:
    """Proof that the user approved one exact proposal in the interface."""

    digest: str


def check_proposal_shape(raw):
    """Structural check used by the plan parser, before any database access."""
    if not isinstance(raw, dict) or not raw.keys() <= PROPOSAL_FIELDS:
        raise ValueError("Invalid rule proposal")
    template = raw.get("template")
    if template not in TEMPLATES:
        raise ValueError("Unknown rule template")
    expected = {"template", "column", "severity", "description", *TEMPLATES[template]["params"]}
    if set(raw) != expected:
        raise ValueError("Rule proposal fields do not match its template")
    for name in ("column", "severity", "description"):
        if not isinstance(raw[name], str) or not raw[name].strip():
            raise ValueError(f"Invalid {name}")
    if raw["severity"] not in SEVERITIES:
        raise ValueError("Invalid severity")
    if len(raw["description"]) > MAX_DESCRIPTION_LENGTH or len(raw["column"]) > 63:
        raise ValueError("Rule proposal text too long")
    if "values" in raw:
        values = raw["values"]
        if (not isinstance(values, list) or not 1 <= len(values) <= MAX_VALUES
                or any(not isinstance(v, str) or not v or len(v) > MAX_VALUE_LENGTH for v in values)):
            raise ValueError("Invalid allowed values")
    if "pattern" in raw:
        pattern = raw["pattern"]
        if not isinstance(pattern, str) or not pattern or len(pattern) > MAX_PATTERN_LENGTH:
            raise ValueError("Invalid pattern")
        try:
            re.compile(pattern)
        except re.error as error:
            raise ValueError("Invalid pattern") from error
    return raw


def validate_proposal(raw, table, schema_metadata):
    """Return a normalized proposal, or raise ValueError with a user-facing message.

    `table` is the single table targeted by the plan; `schema_metadata` is the
    result of inspect_schema() for that table.
    """
    check_proposal_shape(raw)
    if table not in PRIMARY_KEYS:
        raise ValueError(f"Les règles enregistrables portent sur les tables de {SCHEMA} : "
                         + ", ".join(PRIMARY_KEYS) + ".")
    matches = [t for t in schema_metadata.get("tables", [])
               if t["schema"] == SCHEMA and t["name"] == table]
    if len(matches) != 1:
        raise ValueError(f"La table {SCHEMA}.{table} est absente ou inaccessible.")
    columns = {column["name"]: column for column in matches[0]["columns"]}
    column = columns.get(raw["column"])
    if column is None:
        raise ValueError(f"La colonne {raw['column']} n’existe pas dans {SCHEMA}.{table}.")
    if PRIMARY_KEYS[table] not in columns:
        raise ValueError(f"La clé {PRIMARY_KEYS[table]} est absente de {SCHEMA}.{table}.")
    template = TEMPLATES[raw["template"]]
    if template.get("text_only") and column["type"] not in TEXT_TYPES:
        raise ValueError(f"Le modèle {raw['template']} s’applique seulement à une colonne texte.")
    proposal = {
        "template": raw["template"],
        "schema": SCHEMA,
        "table": table,
        "column": raw["column"],
        "params": {name: raw[name] for name in template["params"]},
        "severity": raw["severity"],
        "description": raw["description"].strip(),
    }
    if "values" in proposal["params"]:
        proposal["params"]["values"] = sorted(dict.fromkeys(proposal["params"]["values"]))
    return proposal


def proposal_digest(proposal):
    canonical = json.dumps(proposal, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def approve(proposal):
    """Called by the interface only, when the user clicks the approval button."""
    return Approval(proposal_digest(proposal))


def to_rule(proposal, rule_id="PROPOSITION"):
    """Build an executable Rule from a validated proposal or a saved record."""
    template = TEMPLATES[proposal["template"]]
    return Rule(
        rule_id=rule_id,
        severity=proposal["severity"],
        table=proposal["table"],
        description=proposal["description"],
        query=template["query"],
        identifiers={"table": proposal["table"], "column": proposal["column"],
                     "key": PRIMARY_KEYS[proposal["table"]]},
        params=dict(proposal["params"]),
    )


def describe(proposal):
    """Human-readable, deterministic description of a proposal."""
    template = TEMPLATES[proposal["template"]]
    detail = ""
    if "values" in proposal["params"]:
        detail = " · valeurs : " + ", ".join(f"`{v}`" for v in proposal["params"]["values"])
    if "pattern" in proposal["params"]:
        detail = f" · motif : `{proposal['params']['pattern']}`"
    return (f"{template['label']} sur `{proposal['schema']}.{proposal['table']}.{proposal['column']}`"
            f"{detail} · sévérité {proposal['severity']} · {proposal['description']}")


def ensure_rules_schema(connection):
    with connection.transaction():
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(2026121901)")
            cursor.execute(SCHEMA_SQL.read_text(encoding="utf-8"))


def save_validation_rule(connection, proposal, approval, business_database):
    """Persist one approved rule and return its identifier (USR-001…).

    Raises ApprovalError, and writes nothing, unless `approval` was built from
    this exact proposal. Saving the same rule twice for the same business
    database returns the existing identifier.
    """
    if not isinstance(approval, Approval):
        raise ApprovalError("Aucune approbation explicite pour cette règle.")
    digest = proposal_digest(proposal)
    if approval.digest != digest:
        raise ApprovalError("L’approbation ne correspond pas à la règle présentée.")
    ensure_rules_schema(connection)
    with connection.transaction():
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO validation_rules
                    (business_database, proposal_digest, template, schema_name,
                     table_name, column_name, params, severity, description)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (business_database, proposal_digest) DO NOTHING
                RETURNING rule_id
                """,
                (business_database, digest, proposal["template"], proposal["schema"],
                 proposal["table"], proposal["column"], json.dumps(proposal["params"]),
                 proposal["severity"], proposal["description"]),
            )
            row = cursor.fetchone()
            if row is None:
                cursor.execute(
                    "SELECT rule_id FROM validation_rules "
                    "WHERE business_database = %s AND proposal_digest = %s",
                    (business_database, digest),
                )
                row = cursor.fetchone()
    return row[0]


def list_validation_rules(connection, business_database):
    """Return saved rules for one business database, as proposals with their id."""
    ensure_rules_schema(connection)
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT rule_id, template, schema_name, table_name, column_name,
                   params, severity, description, approved_at
            FROM validation_rules WHERE business_database = %s ORDER BY id
            """,
            (business_database,),
        )
        rows = cursor.fetchall()
    records = []
    for rule_id, template, schema, table, column, params, severity, description, approved_at in rows:
        if template not in TEMPLATES or table not in PRIMARY_KEYS:
            continue  # ignore a record this version cannot execute safely
        records.append({
            "rule_id": rule_id, "template": template, "schema": schema, "table": table,
            "column": column, "params": params if isinstance(params, dict) else json.loads(params),
            "severity": severity, "description": description,
            "approved_at": approved_at.isoformat() if approved_at else None,
        })
    return records


def business_database_key(settings):
    """Scope saved rules to one business database, without credentials."""
    return f"{settings.get('host')}:{settings.get('port')}/{settings.get('dbname')}"
