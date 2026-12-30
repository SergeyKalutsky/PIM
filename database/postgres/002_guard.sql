-- Защита от очистки таблиц в обход построчного аудита.
CREATE FUNCTION audit.reject_erasure() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog AS $$
BEGIN
    RAISE EXCEPTION 'Очистка каталога или изменение истории запрещены';
END $$;
CREATE TRIGGER keep_articles BEFORE TRUNCATE ON catalog.article
FOR EACH STATEMENT EXECUTE FUNCTION audit.reject_erasure();
CREATE TRIGGER keep_categories BEFORE TRUNCATE ON catalog.category
FOR EACH STATEMENT EXECUTE FUNCTION audit.reject_erasure();
CREATE TRIGGER keep_history BEFORE TRUNCATE OR UPDATE OR DELETE ON audit.change_log
FOR EACH STATEMENT EXECUTE FUNCTION audit.reject_erasure();
