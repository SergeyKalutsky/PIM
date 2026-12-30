-- Исполнять только в gs_pim. Изменения теста остаются внутри транзакции.
BEGIN;
SET LOCAL lock_timeout='3s';
DO $$
DECLARE
    k text;
    original text;
BEGIN
    SELECT public_id,name INTO STRICT k,original FROM catalog.article WHERE brand='GS' AND code='ASC0009';
    UPDATE catalog.article SET name='Проверка аудита' WHERE public_id=k;
    IF NOT EXISTS (SELECT FROM audit.change_log WHERE batch=pg_current_xact_id()
        AND db_actor=session_user AND action='UPDATE' AND record_key=k
        AND (old_values->>'name') IS NOT DISTINCT FROM original
        AND new_values->>'name'='Проверка аудита') THEN
        RAISE EXCEPTION 'Не зафиксированы значения до и после';
    END IF;
    BEGIN
        UPDATE catalog.article SET public_id='test' WHERE public_id=k;
        RAISE EXCEPTION USING ERRCODE='P0004', MESSAGE='Разрешена смена ключа';
    EXCEPTION WHEN raise_exception THEN
        IF SQLERRM NOT LIKE 'Сохраните постоянный%' THEN RAISE; END IF;
    END;
    BEGIN
        UPDATE audit.change_log SET source='test' WHERE false;
        RAISE EXCEPTION USING ERRCODE='P0004', MESSAGE='Разрешено исправление истории';
    EXCEPTION WHEN raise_exception THEN
        IF SQLERRM NOT LIKE 'Очистка каталога%' THEN RAISE; END IF;
    END;
END $$;
ROLLBACK;
SELECT entity,action,count(*) FROM audit.change_log GROUP BY entity,action ORDER BY entity;
