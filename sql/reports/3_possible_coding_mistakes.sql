-- Accounts used only once for a supplier that has 10 or more invoices.
-- These are not always wrong, but they are worth a look.
WITH counts AS (
    SELECT id, row_number, supplier, description, amount, account,
           COUNT(*) OVER (PARTITION BY supplier, account) AS times_used,
           COUNT(*) OVER (PARTITION BY supplier)          AS supplier_total
    FROM entries
    WHERE file_id = :file_id AND source = 'file'
)
SELECT row_number, supplier, description, amount, account, supplier_total
FROM counts
WHERE times_used = 1 AND supplier_total >= 10
ORDER BY amount DESC;
