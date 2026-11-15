-- Exécuter après 01_schema.sql, dans la même base.
-- Données fictives déterministes, sans accès à un service externe.
-- Ce script attend des tables vides. Un second lancement échoue sans les effacer.
-- Les anomalies sont injectées en fin de transaction pour tester l'agent.
BEGIN;

INSERT INTO commerce_demo.customers
    (customer_id, customer_reference, full_name, email, country_code, created_at)
SELECT n, 'CLI-' || LPAD(n::TEXT, 3, '0'), 'Client fictif ' || n,
       'client' || n || '@example.com',
       (ARRAY['FR', 'BE', 'DE', 'ES', 'IT'])[((n - 1) % 5) + 1],
       TIMESTAMPTZ '2026-09-01 08:00:00+00' + (n - 1) * INTERVAL '1 day'
FROM generate_series(1, 30) AS s(n);

INSERT INTO commerce_demo.products
    (product_id, sku, product_name, category, unit_price_ttc, currency)
SELECT n, 'SKU-' || LPAD(n::TEXT, 3, '0'), 'Produit fictif ' || n,
       (ARRAY['bureau', 'maison', 'accessoires'])[((n - 1) % 3) + 1],
       (10 + n * 2.50)::NUMERIC(12, 2), 'EUR'
FROM generate_series(1, 12) AS s(n);

INSERT INTO commerce_demo.orders
    (order_id, external_reference, customer_id, status, ordered_at,
     total_amount_ttc, currency)
SELECT n, 'CMD-' || LPAD(n::TEXT, 4, '0'), ((n - 1) % 30) + 1,
       CASE WHEN n <= 50 THEN 'shipped'
            WHEN n <= 80 THEN 'paid'
            WHEN n <= 90 THEN 'pending'
            ELSE 'cancelled' END,
       TIMESTAMPTZ '2026-10-01 09:00:00+00' + (n - 1) * INTERVAL '6 hours',
       0, 'EUR'
FROM generate_series(1, 100) AS s(n);

INSERT INTO commerce_demo.order_items
    (order_item_id, order_id, product_id, quantity, unit_price_ttc, line_amount_ttc)
SELECT (o.order_id - 1) * 2 + line_number,
       o.order_id, p.product_id, line_number,
       p.unit_price_ttc, p.unit_price_ttc * line_number
FROM commerce_demo.orders AS o
CROSS JOIN generate_series(1, 2) AS lines(line_number)
JOIN commerce_demo.products AS p
  ON p.product_id = ((o.order_id + line_number - 2) % 12) + 1;

UPDATE commerce_demo.orders AS o
SET total_amount_ttc = totals.amount
FROM (
    SELECT order_id, SUM(line_amount_ttc) AS amount
    FROM commerce_demo.order_items GROUP BY order_id
) AS totals
WHERE totals.order_id = o.order_id;

INSERT INTO commerce_demo.payments
    (payment_id, payment_reference, order_id, status, amount_ttc,
     currency, paid_at, payment_method)
SELECT order_id, 'PAY-' || LPAD(order_id::TEXT, 4, '0'), order_id,
       'succeeded', total_amount_ttc, currency, ordered_at + INTERVAL '5 minutes',
       CASE WHEN order_id % 2 = 0 THEN 'card' ELSE 'bank_transfer' END
FROM commerce_demo.orders
WHERE order_id <= 80;

INSERT INTO commerce_demo.refunds
    (refund_id, refund_reference, payment_id, status, amount_ttc,
     currency, refunded_at, reason)
SELECT CASE WHEN payment_id = 10 THEN 1 ELSE 2 END,
       'REF-' || LPAD(payment_id::TEXT, 4, '0'), payment_id, 'succeeded',
       ROUND(amount_ttc * 0.25, 2), currency,
       paid_at + INTERVAL '2 days', 'Retour partiel fictif'
FROM commerce_demo.payments
WHERE payment_id IN (10, 20);

-- Anomalies intentionnelles. Garder ce script hors du corpus RAG métier :
-- il donne les réponses des investigations de démonstration.
UPDATE commerce_demo.customers SET email = NULL WHERE customer_id = 3;
UPDATE commerce_demo.customers SET email = ' CLIENT5@example.com ' WHERE customer_id = 4;
UPDATE commerce_demo.customers SET email = 'adresse-invalide' WHERE customer_id = 6;
UPDATE commerce_demo.customers SET country_code = 'XX' WHERE customer_id = 7;

UPDATE commerce_demo.orders SET total_amount_ttc = total_amount_ttc + 10 WHERE order_id = 81;
UPDATE commerce_demo.orders SET customer_id = NULL WHERE order_id = 82;
UPDATE commerce_demo.orders SET external_reference = 'CMD-0082' WHERE order_id = 83;
UPDATE commerce_demo.orders SET external_reference = NULL WHERE order_id = 84;
UPDATE commerce_demo.orders SET ordered_at = TIMESTAMPTZ '2026-11-05 09:00:00+00' WHERE order_id = 85;
UPDATE commerce_demo.orders SET currency = 'USD' WHERE order_id = 9;

UPDATE commerce_demo.payments SET currency = 'USD' WHERE payment_id = 8;
UPDATE commerce_demo.payments SET amount_ttc = amount_ttc - 10 WHERE payment_id = 12;
UPDATE commerce_demo.payments SET status = 'failed' WHERE payment_id = 13;

INSERT INTO commerce_demo.payments
    (payment_id, payment_reference, order_id, status, amount_ttc,
     currency, paid_at, payment_method)
SELECT 81, 'PAY-DOUBLON-0014', order_id, 'succeeded', total_amount_ttc,
       currency, ordered_at + INTERVAL '10 minutes', 'card'
FROM commerce_demo.orders WHERE order_id = 14;

UPDATE commerce_demo.payments
SET paid_at = paid_at - INTERVAL '1 day'
WHERE payment_id = 15;

UPDATE commerce_demo.order_items
SET line_amount_ttc = line_amount_ttc + 7
WHERE order_item_id = 31;

DELETE FROM commerce_demo.order_items
WHERE order_id = 17;

UPDATE commerce_demo.orders
SET status = 'cancelled'
WHERE order_id = 18;

UPDATE commerce_demo.refunds AS r
SET amount_ttc = p.amount_ttc + 5
FROM commerce_demo.payments AS p
WHERE r.refund_id = 1
  AND r.payment_id = p.payment_id;

INSERT INTO commerce_demo.refunds
    (refund_id, refund_reference, payment_id, status, amount_ttc,
     currency, refunded_at, reason)
SELECT 3, 'REF-CUMUL-0020', payment_id, 'succeeded', amount_ttc,
       currency, paid_at + INTERVAL '3 days',
       'Second remboursement fictif'
FROM commerce_demo.payments
WHERE payment_id = 20;

SELECT setval(
    pg_get_serial_sequence('commerce_demo.customers', 'customer_id'),
    (SELECT MAX(customer_id) FROM commerce_demo.customers)
);

SELECT setval(
    pg_get_serial_sequence('commerce_demo.products', 'product_id'),
    (SELECT MAX(product_id) FROM commerce_demo.products)
);

SELECT setval(
    pg_get_serial_sequence('commerce_demo.orders', 'order_id'),
    (SELECT MAX(order_id) FROM commerce_demo.orders)
);

SELECT setval(
    pg_get_serial_sequence('commerce_demo.order_items', 'order_item_id'),
    (SELECT MAX(order_item_id) FROM commerce_demo.order_items)
);

SELECT setval(
    pg_get_serial_sequence('commerce_demo.payments', 'payment_id'),
    (SELECT MAX(payment_id) FROM commerce_demo.payments)
);

SELECT setval(
    pg_get_serial_sequence('commerce_demo.refunds', 'refund_id'),
    (SELECT MAX(refund_id) FROM commerce_demo.refunds)
);

COMMIT;

SELECT 'customers' AS table_name, COUNT(*) AS row_count
FROM commerce_demo.customers
UNION ALL SELECT 'products', COUNT(*) FROM commerce_demo.products
UNION ALL SELECT 'orders', COUNT(*) FROM commerce_demo.orders
UNION ALL SELECT 'order_items', COUNT(*) FROM commerce_demo.order_items
UNION ALL SELECT 'payments', COUNT(*) FROM commerce_demo.payments
UNION ALL SELECT 'refunds', COUNT(*) FROM commerce_demo.refunds;