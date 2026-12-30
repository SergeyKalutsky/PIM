-- Поиск по автомобилю. Перед просмотром артикулов выберите модификацию.
SELECT DISTINCT provider,external_id,make,model,variant,engine_codes,brand,code,category
FROM dated_fitment
WHERE make='Audi' COLLATE NOCASE AND model LIKE 'Q7%'
  AND start_month<='2013-12' AND (end_month IS NULL OR end_month>='2013-01')
  AND variant LIKE '3.0 TDI%'
ORDER BY provider,model,variant,code;

-- Проверка аналогов, включая ожидающие проверки и отклонённые записи.
SELECT brand,code,kind,label,value,status,reviewer FROM cross_reference
WHERE search_key='7l8616006a';

-- Поставщики артикула, включая неподтверждённые связи с заводами.
SELECT a.code,o.name,i.order_code,f.site,s.status,q.reference,q.currency,
       q.min_qty,q.pack_multiple,q.lead_days,b.from_qty,b.unit_price_micros / 1000000.0 price
FROM article a JOIN sourcing s ON s.article_id=a.id JOIN supplier_item i ON i.id=s.item_id
JOIN organization o ON o.id=i.supplier_id LEFT JOIN factory f ON f.id=s.factory_id
LEFT JOIN quotation q ON q.sourcing_id=s.id LEFT JOIN price_break b ON b.quote_id=q.id
WHERE a.brand='GS' AND a.code='ASC0009';

-- Чертежи артикула и поставщика с указанием версии и сведений об утверждении.
SELECT a.code,s.item_id,d.document_number,r.version,r.status,r.uri,r.approved_by
FROM attachment x JOIN revision r ON r.id=x.revision_id JOIN document d ON d.id=r.document_id
LEFT JOIN sourcing s ON s.id=x.sourcing_id JOIN article a ON a.id=coalesce(x.article_id,s.article_id)
WHERE a.brand='GS' AND a.code='ASC0009' AND d.kind='drawing';
