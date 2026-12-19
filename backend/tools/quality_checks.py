"""Predefined business-rule checks from data_quality_demo/01_doc_metier.md.

Each rule is a fixed SQL query written by us, never by the model. A rule query
returns one row per evaluated entity with three columns:

    entity_id  TEXT   technical key of the entity (prefixed by table if needed)
    outcome    TEXT   'ok', 'fail' or 'not_evaluable'
    observed   TEXT   value that justifies a failure (NULL when ok)

`run_quality_checks()` wraps every query in the same aggregate, so PostgreSQL
returns only counts and a bounded sample of failing keys, never full tables.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from time import monotonic

import psycopg
from psycopg import sql

SCHEMA = "commerce_demo"
# CAD-01: reference instant for reproducible investigations on the demo set.
DEFAULT_REFERENCE_TIME = datetime(2026, 10, 31, 23, 59, 59, tzinfo=timezone.utc)
EMAIL_REGEX = r"^[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}$"
ALLOWED_COUNTRIES = ("FR", "BE", "DE", "ES", "IT")


@dataclass(frozen=True)
class Rule:
    rule_id: str
    severity: str
    table: str
    description: str
    query: str  # uses {s} for the schema and %(ref)s for the reference instant
    reads: tuple = ()  # every table the query reads; defaults to the reported table(s)
    identifiers: dict = field(default_factory=dict)  # extra {name} -> SQL identifier
    params: dict = field(default_factory=dict)  # extra %(name)s bind parameters

    @property
    def targets(self):
        return tuple(name.strip() for name in self.table.split(","))

    @property
    def tables_read(self):
        return self.reads or self.targets


RULES = [
    Rule("DQ-C01", "error", "customers", "Email présent et au format accepté", """
        SELECT customer_id::text,
               CASE WHEN NULLIF(BTRIM(email), '') IS NULL THEN 'fail'
                    WHEN BTRIM(email) !~* %(email_regex)s THEN 'fail'
                    ELSE 'ok' END,
               CASE WHEN email IS NULL THEN 'NULL'
                    WHEN BTRIM(email) = '' THEN 'vide'
                    WHEN BTRIM(email) !~* %(email_regex)s THEN email END
        FROM {s}.customers
    """),
    Rule("DQ-C02", "error", "customers", "Unicité de LOWER(BTRIM(email))", """
        SELECT customer_id::text,
               CASE WHEN COUNT(*) OVER (PARTITION BY LOWER(BTRIM(email))) > 1
                    THEN 'fail' ELSE 'ok' END,
               CASE WHEN COUNT(*) OVER (PARTITION BY LOWER(BTRIM(email))) > 1
                    THEN LOWER(BTRIM(email)) END
        FROM {s}.customers
        WHERE NULLIF(BTRIM(email), '') IS NOT NULL
    """),
    Rule("DQ-C03", "warning", "customers", "Pays dans FR, BE, DE, ES, IT", """
        SELECT customer_id::text,
               CASE WHEN country_code = ANY(%(countries)s) THEN 'ok' ELSE 'fail' END,
               CASE WHEN country_code IS NULL THEN 'NULL'
                    WHEN NOT country_code = ANY(%(countries)s) THEN country_code END
        FROM {s}.customers
    """),
    Rule("DQ-C04", "warning", "customers", "Nom d'affichage non vide", """
        SELECT customer_id::text,
               CASE WHEN BTRIM(full_name) = '' THEN 'fail' ELSE 'ok' END,
               CASE WHEN BTRIM(full_name) = '' THEN 'vide' END
        FROM {s}.customers
    """),
    Rule("DQ-C05", "error", "customers", "Création du compte avant la référence", """
        SELECT customer_id::text,
               CASE WHEN created_at > %(ref)s THEN 'fail' ELSE 'ok' END,
               CASE WHEN created_at > %(ref)s THEN created_at::text END
        FROM {s}.customers
    """),
    Rule("DQ-C06", "warning", "customers", "Référence client au format CLI-000", """
        SELECT customer_id::text,
               CASE WHEN customer_reference ~ '^CLI-[0-9]{{3}}$' THEN 'ok' ELSE 'fail' END,
               CASE WHEN customer_reference !~ '^CLI-[0-9]{{3}}$' THEN customer_reference END
        FROM {s}.customers
    """),
    Rule("DQ-PR01", "warning", "products", "SKU au format SKU-000", """
        SELECT product_id::text,
               CASE WHEN sku ~ '^SKU-[0-9]{{3}}$' THEN 'ok' ELSE 'fail' END,
               CASE WHEN sku !~ '^SKU-[0-9]{{3}}$' THEN sku END
        FROM {s}.products
    """),
    Rule("DQ-PR02", "warning", "products", "Nom non vide et catégorie autorisée", """
        SELECT product_id::text,
               CASE WHEN BTRIM(product_name) = ''
                      OR category NOT IN ('bureau', 'maison', 'accessoires')
                    THEN 'fail' ELSE 'ok' END,
               CASE WHEN BTRIM(product_name) = '' THEN 'nom vide'
                    WHEN category NOT IN ('bureau', 'maison', 'accessoires') THEN category END
        FROM {s}.products
    """),
    Rule("DQ-O01", "error", "orders", "Référence commerciale présente et unique", """
        SELECT order_id::text,
               CASE WHEN NULLIF(BTRIM(external_reference), '') IS NULL THEN 'fail'
                    WHEN COUNT(*) OVER (PARTITION BY UPPER(BTRIM(external_reference))) > 1
                    THEN 'fail' ELSE 'ok' END,
               CASE WHEN external_reference IS NULL THEN 'NULL'
                    WHEN BTRIM(external_reference) = '' THEN 'vide'
                    WHEN COUNT(*) OVER (PARTITION BY UPPER(BTRIM(external_reference))) > 1
                    THEN 'doublon ' || UPPER(BTRIM(external_reference)) END
        FROM {s}.orders
    """),
    Rule("DQ-O02", "error", "orders", "Client renseigné", """
        SELECT order_id::text,
               CASE WHEN customer_id IS NULL THEN 'fail' ELSE 'ok' END,
               CASE WHEN customer_id IS NULL THEN 'NULL' END
        FROM {s}.orders
    """),
    Rule("DQ-O03", "error", "orders", "Commande après création du client et avant la référence", """
        SELECT o.order_id::text,
               CASE WHEN o.ordered_at > %(ref)s OR o.ordered_at < c.created_at
                    THEN 'fail' ELSE 'ok' END,
               CASE WHEN o.ordered_at > %(ref)s THEN 'future ' || o.ordered_at::text
                    WHEN o.ordered_at < c.created_at
                    THEN o.ordered_at::text || ' < client ' || c.created_at::text END
        FROM {s}.orders AS o
        LEFT JOIN {s}.customers AS c ON c.customer_id = o.customer_id
    """, reads=('orders', 'customers')),
    Rule("DQ-O04", "critical", "orders", "Au moins une ligne par commande", """
        SELECT o.order_id::text,
               CASE WHEN EXISTS (SELECT 1 FROM {s}.order_items i WHERE i.order_id = o.order_id)
                    THEN 'ok' ELSE 'fail' END,
               CASE WHEN NOT EXISTS (SELECT 1 FROM {s}.order_items i WHERE i.order_id = o.order_id)
                    THEN '0 ligne' END
        FROM {s}.orders AS o
    """, reads=('orders', 'order_items')),
    Rule("DQ-L01", "critical", "order_items", "line_amount = ROUND(quantity * unit_price, 2)", """
        SELECT order_item_id::text,
               CASE WHEN line_amount_ttc = ROUND(quantity * unit_price_ttc, 2)
                    THEN 'ok' ELSE 'fail' END,
               CASE WHEN line_amount_ttc <> ROUND(quantity * unit_price_ttc, 2)
                    THEN line_amount_ttc::text || ' ≠ ' || ROUND(quantity * unit_price_ttc, 2)::text END
        FROM {s}.order_items
    """),
    Rule("DQ-O05", "critical", "orders", "Total = somme des lignes déclarées", """
        WITH lines AS (
            SELECT order_id, SUM(line_amount_ttc) AS amount
            FROM {s}.order_items GROUP BY order_id
        )
        SELECT o.order_id::text,
               CASE WHEN o.total_amount_ttc = COALESCE(l.amount, 0) THEN 'ok' ELSE 'fail' END,
               CASE WHEN o.total_amount_ttc <> COALESCE(l.amount, 0)
                    THEN o.total_amount_ttc::text || ' ≠ ' || COALESCE(l.amount, 0)::text END
        FROM {s}.orders AS o LEFT JOIN lines AS l ON l.order_id = o.order_id
    """, reads=('orders', 'order_items')),
    Rule("DQ-M01", "error", "products, orders, payments, refunds", "Devise exactement EUR", """
        SELECT entity_id,
               CASE WHEN currency = 'EUR' THEN 'ok' ELSE 'fail' END,
               CASE WHEN currency IS DISTINCT FROM 'EUR' THEN COALESCE(currency, 'NULL') END
        FROM (
            SELECT 'products:' || product_id AS entity_id, currency FROM {s}.products
            UNION ALL SELECT 'orders:' || order_id, currency FROM {s}.orders
            UNION ALL SELECT 'payments:' || payment_id, currency FROM {s}.payments
            UNION ALL SELECT 'refunds:' || refund_id, currency FROM {s}.refunds
        ) AS all_currencies
    """),
    Rule("DQ-P01", "critical", "payments", "Devise du paiement = devise de la commande", """
        SELECT p.payment_id::text,
               CASE WHEN p.currency = o.currency THEN 'ok' ELSE 'fail' END,
               CASE WHEN p.currency IS DISTINCT FROM o.currency
                    THEN p.currency || ' ≠ commande ' || o.currency END
        FROM {s}.payments AS p JOIN {s}.orders AS o ON o.order_id = p.order_id
    """, reads=('payments', 'orders')),
    Rule("DQ-P02", "critical", "orders", "Paiements succeeded = total (paid/shipped)", """
        WITH paid AS (
            SELECT order_id,
                   SUM(amount_ttc) AS amount,
                   BOOL_AND(currency = 'EUR') AS all_eur
            FROM {s}.payments WHERE status = 'succeeded' GROUP BY order_id
        )
        SELECT o.order_id::text,
               CASE WHEN o.currency <> 'EUR' OR NOT COALESCE(p.all_eur, true)
                    THEN 'not_evaluable'
                    WHEN COALESCE(p.amount, 0) = o.total_amount_ttc THEN 'ok'
                    ELSE 'fail' END,
               CASE WHEN o.currency <> 'EUR' OR NOT COALESCE(p.all_eur, true)
                    THEN 'devise non EUR (voir DQ-M01/DQ-P01)'
                    WHEN COALESCE(p.amount, 0) <> o.total_amount_ttc
                    THEN 'encaissé ' || COALESCE(p.amount, 0)::text
                         || ' ≠ total ' || o.total_amount_ttc::text END
        FROM {s}.orders AS o LEFT JOIN paid AS p ON p.order_id = o.order_id
        WHERE o.status IN ('paid', 'shipped')
    """, reads=('orders', 'payments')),
    Rule("DQ-P03", "error", "payments", "Paiement réussi entre commande et référence", """
        SELECT p.payment_id::text,
               CASE WHEN p.paid_at < o.ordered_at OR p.paid_at > %(ref)s
                    THEN 'fail' ELSE 'ok' END,
               CASE WHEN p.paid_at < o.ordered_at
                    THEN p.paid_at::text || ' < commande ' || o.ordered_at::text
                    WHEN p.paid_at > %(ref)s THEN 'future ' || p.paid_at::text END
        FROM {s}.payments AS p JOIN {s}.orders AS o ON o.order_id = p.order_id
        WHERE p.status = 'succeeded'
    """, reads=('payments', 'orders')),
    Rule("DQ-R01", "critical", "refunds", "Remboursement réussi sur paiement réussi", """
        SELECT r.refund_id::text,
               CASE WHEN p.status = 'succeeded' THEN 'ok' ELSE 'fail' END,
               CASE WHEN p.status <> 'succeeded' THEN 'paiement ' || p.status END
        FROM {s}.refunds AS r JOIN {s}.payments AS p ON p.payment_id = r.payment_id
        WHERE r.status = 'succeeded'
    """, reads=('refunds', 'payments')),
    Rule("DQ-R02", "critical", "payments", "Cumul des remboursements ≤ paiement", """
        WITH refunded AS (
            SELECT payment_id, SUM(amount_ttc) AS amount,
                   BOOL_AND(currency = 'EUR') AS all_eur,
                   BOOL_AND(currency IS NOT DISTINCT FROM
                            (SELECT currency FROM {s}.payments p2
                             WHERE p2.payment_id = r.payment_id)) AS same_currency
            FROM {s}.refunds AS r WHERE status = 'succeeded' GROUP BY payment_id
        )
        SELECT p.payment_id::text,
               CASE WHEN p.currency <> 'EUR' OR NOT COALESCE(r.all_eur AND r.same_currency, true)
                    THEN 'not_evaluable'
                    WHEN COALESCE(r.amount, 0) <= p.amount_ttc THEN 'ok'
                    ELSE 'fail' END,
               CASE WHEN p.currency <> 'EUR' OR NOT COALESCE(r.all_eur AND r.same_currency, true)
                    THEN 'devise non EUR ou différente (voir DQ-R03/DQ-M01)'
                    WHEN COALESCE(r.amount, 0) > p.amount_ttc
                    THEN 'remboursé ' || r.amount::text || ' > payé ' || p.amount_ttc::text END
        FROM {s}.payments AS p LEFT JOIN refunded AS r ON r.payment_id = p.payment_id
    """, reads=('payments', 'refunds')),
    Rule("DQ-R03", "critical", "refunds", "Devise du remboursement = devise du paiement", """
        SELECT r.refund_id::text,
               CASE WHEN r.currency = p.currency THEN 'ok' ELSE 'fail' END,
               CASE WHEN r.currency IS DISTINCT FROM p.currency
                    THEN r.currency || ' ≠ paiement ' || p.currency END
        FROM {s}.refunds AS r JOIN {s}.payments AS p ON p.payment_id = r.payment_id
    """, reads=('refunds', 'payments')),
    Rule("DQ-R04", "error", "refunds", "Remboursement réussi entre paiement et référence", """
        SELECT r.refund_id::text,
               CASE WHEN r.refunded_at < p.paid_at OR r.refunded_at > %(ref)s
                    THEN 'fail' ELSE 'ok' END,
               CASE WHEN r.refunded_at < p.paid_at
                    THEN r.refunded_at::text || ' < paiement ' || p.paid_at::text
                    WHEN r.refunded_at > %(ref)s THEN 'future ' || r.refunded_at::text END
        FROM {s}.refunds AS r JOIN {s}.payments AS p ON p.payment_id = r.payment_id
        WHERE r.status = 'succeeded'
    """, reads=('refunds', 'payments')),
    Rule("DQ-O06", "critical", "orders", "Commande annulée : solde net nul", """
        WITH paid AS (
            SELECT order_id, SUM(amount_ttc) AS amount, BOOL_AND(currency = 'EUR') AS all_eur
            FROM {s}.payments WHERE status = 'succeeded' GROUP BY order_id
        ), refunded AS (
            SELECT p.order_id, SUM(r.amount_ttc) AS amount,
                   BOOL_AND(r.currency = 'EUR' AND r.currency = p.currency) AS all_eur
            FROM {s}.refunds AS r
            JOIN {s}.payments AS p ON p.payment_id = r.payment_id AND p.status = 'succeeded'
            WHERE r.status = 'succeeded' GROUP BY p.order_id
        )
        SELECT o.order_id::text,
               CASE WHEN NOT COALESCE(pa.all_eur, true) OR NOT COALESCE(re.all_eur, true)
                    THEN 'not_evaluable'
                    WHEN COALESCE(pa.amount, 0) = COALESCE(re.amount, 0) THEN 'ok'
                    ELSE 'fail' END,
               CASE WHEN NOT COALESCE(pa.all_eur, true) OR NOT COALESCE(re.all_eur, true)
                    THEN 'devise non EUR (voir DQ-M01/DQ-P01/DQ-R03)'
                    WHEN COALESCE(pa.amount, 0) <> COALESCE(re.amount, 0)
                    THEN 'payé ' || COALESCE(pa.amount, 0)::text
                         || ', remboursé ' || COALESCE(re.amount, 0)::text END
        FROM {s}.orders AS o
        LEFT JOIN paid AS pa ON pa.order_id = o.order_id
        LEFT JOIN refunded AS re ON re.order_id = o.order_id
        WHERE o.status = 'cancelled'
    """, reads=('orders', 'payments', 'refunds')),
]
RULES_BY_ID = {rule.rule_id: rule for rule in RULES}

_AGGREGATE = """
    SELECT COUNT(*) FILTER (WHERE outcome <> 'not_evaluable'),
           COUNT(*) FILTER (WHERE outcome = 'fail'),
           COUNT(*) FILTER (WHERE outcome = 'not_evaluable'),
           (ARRAY_AGG(entity_id ORDER BY sort_key, entity_id)
                FILTER (WHERE outcome = 'fail'))[1:%(sample)s],
           (ARRAY_AGG(observed ORDER BY sort_key, entity_id)
                FILTER (WHERE outcome = 'fail'))[1:%(sample)s],
           (ARRAY_AGG(entity_id ORDER BY sort_key, entity_id)
                FILTER (WHERE outcome = 'not_evaluable'))[1:%(sample)s]
    FROM (
        SELECT entity_id, outcome, observed,
               NULLIF(REGEXP_REPLACE(entity_id, '\\D', '', 'g'), '')::bigint AS sort_key
        FROM ({rule_query}) AS evaluated(entity_id, outcome, observed)
    ) AS rows
"""


def run_quality_checks(connection, rule_ids=None, reference_time=DEFAULT_REFERENCE_TIME,
                       sample_limit=10, timeout_seconds=30, schema_name=SCHEMA,
                       extra_rules=()):
    """Run predefined rules and return one aggregate result per rule.

    `extra_rules` are rules built by Python from approved, structured records
    (see backend/validation_rules.py), never from model text. Unknown rule ids
    raise ValueError before any SQL runs. A failing rule is reported with status
    'error' and does not stop the others.
    """
    catalogue = {**RULES_BY_ID, **{rule.rule_id: rule for rule in extra_rules}}
    if rule_ids is None:
        selected = list(catalogue.values())
    else:
        unknown = [rule_id for rule_id in rule_ids if rule_id not in catalogue]
        if unknown:
            raise ValueError(f"Règles inconnues : {', '.join(unknown)}")
        selected = [catalogue[rule_id] for rule_id in dict.fromkeys(rule_ids)]
    if not isinstance(sample_limit, int) or not 0 <= sample_limit <= 50:
        raise ValueError("sample_limit doit être un entier entre 0 et 50")

    base_parameters = {
        "ref": reference_time,
        "email_regex": EMAIL_REGEX,
        "countries": list(ALLOWED_COUNTRIES),
        "sample": sample_limit,
    }
    deadline = monotonic() + timeout_seconds
    results = []
    with connection.cursor() as cursor:
        for rule in selected:
            base = {"rule_id": rule.rule_id, "severity": rule.severity,
                    "table": rule.table, "description": rule.description}
            remaining_ms = int((deadline - monotonic()) * 1000)
            if remaining_ms <= 0:
                results.append({**base, "status": "error",
                                "error": "Budget de temps des contrôles dépassé"})
                continue
            identifiers = {name: sql.Identifier(value) for name, value in rule.identifiers.items()}
            query = sql.SQL(_AGGREGATE.replace("{rule_query}", rule.query)).format(
                s=sql.Identifier(schema_name), **identifiers)
            try:
                with connection.transaction():
                    cursor.execute("SELECT set_config('statement_timeout', %s, true)",
                                   (str(min(remaining_ms, 10000)),))
                    cursor.execute("SELECT set_config('lock_timeout', '3000', true)")
                    cursor.execute(query, {**rule.params, **base_parameters})
                    checked, failed, not_evaluable, ids, observed, ne_ids = cursor.fetchone()
            except psycopg.Error as error:
                results.append({**base, "status": "error",
                                "error": type(error).__name__})
                continue
            if failed:
                status = "fail"
            elif checked:
                status = "pass"
            else:
                status = "not_evaluable" if not_evaluable else "pass"
            results.append({
                **base,
                "status": status,
                "checked_count": checked,
                "failed_count": failed,
                "not_evaluable_count": not_evaluable,
                "conformity_rate": None if not checked else round(1 - failed / checked, 4),
                "sample_failures": [
                    {"entity_id": entity, "observed": value}
                    for entity, value in zip(ids or [], observed or [])
                ],
                "sample_not_evaluable": list(ne_ids or []),
            })
    return {"schema": schema_name, "reference_time": reference_time.isoformat(),
            "results": results}
