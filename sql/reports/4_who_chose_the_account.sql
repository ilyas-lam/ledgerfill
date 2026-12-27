-- Who chose each account: the original file, the model or a person
SELECT COALESCE(source, 'still blank')                     AS chosen_by,
       COUNT(*)                                            AS invoices,
       ROUND(SUM(amount), 2)                               AS total,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1)  AS share_pct
FROM entries
WHERE file_id = :file_id
GROUP BY source
ORDER BY invoices DESC;
