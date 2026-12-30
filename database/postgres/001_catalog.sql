-- Первичная установка только в пустой базе gs_pim. Транзакцией управляет загрузчик.
DO $$ BEGIN
    IF current_database()<>'gs_pim'
        OR EXISTS (SELECT FROM pg_namespace WHERE nspname NOT IN ('public','information_schema') AND nspname !~ '^pg_')
        OR EXISTS (SELECT FROM pg_class WHERE relnamespace='public'::regnamespace)
        OR EXISTS (SELECT FROM pg_type WHERE typnamespace='public'::regnamespace)
        OR EXISTS (SELECT FROM pg_proc WHERE pronamespace='public'::regnamespace)
        OR EXISTS (SELECT FROM pg_extension WHERE extname<>'plpgsql')
    THEN RAISE EXCEPTION 'Для установки требуется новая пустая база gs_pim'; END IF;
END $$;
REVOKE ALL ON DATABASE gs_pim FROM PUBLIC;
CREATE SCHEMA accounts;
CREATE SCHEMA catalog;
CREATE SCHEMA engineering;
CREATE SCHEMA procurement;
CREATE SCHEMA staging;
CREATE SCHEMA publication;
CREATE SCHEMA audit;

CREATE TABLE catalog.category (
    code text PRIMARY KEY,
    parent text REFERENCES catalog.category DEFERRABLE INITIALLY DEFERRED,
    name text NOT NULL,
    name_ru text NOT NULL,
    CHECK (parent <> code)
);
CREATE TABLE catalog.article (
    public_id text PRIMARY KEY DEFAULT replace(gen_random_uuid()::text,'-',''),
    brand text NOT NULL,
    code text NOT NULL,
    category text NOT NULL,
    name text,
    lifecycle text NOT NULL DEFAULT 'draft',
    order_row integer,
    category_code text REFERENCES catalog.category,
    UNIQUE (brand,code)
);
CREATE INDEX article_category ON catalog.article(category_code);

CREATE FUNCTION catalog.check_tree() RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog AS $$
BEGIN
    IF TG_OP='UPDATE' AND NEW.code IS DISTINCT FROM OLD.code THEN
        RAISE EXCEPTION 'Код категории изменять нельзя';
    END IF;
    IF EXISTS (
        WITH RECURSIVE tree(code) AS (
            SELECT NEW.parent UNION
            SELECT c.parent FROM catalog.category c JOIN tree t ON t.code=c.code
        ) SELECT 1 FROM tree WHERE code=NEW.code
    ) THEN
        RAISE EXCEPTION 'Циклическая связь категорий';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER check_tree AFTER INSERT OR UPDATE ON catalog.category
FOR EACH ROW EXECUTE FUNCTION catalog.check_tree();

CREATE TABLE audit.change_log (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    stamp timestamptz NOT NULL DEFAULT clock_timestamp(),
    db_actor text NOT NULL DEFAULT session_user,
    source text NOT NULL DEFAULT current_setting('application_name'),
    batch xid8 NOT NULL DEFAULT pg_current_xact_id(),
    entity text NOT NULL,
    action text NOT NULL CHECK(action IN ('INSERT','UPDATE','DELETE')),
    record_key text NOT NULL,
    old_values jsonb,
    new_values jsonb
);
CREATE INDEX change_record ON audit.change_log(entity,record_key,id);
CREATE FUNCTION audit.catalog_write() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog AS $$
DECLARE
    before_row jsonb;
    after_row jsonb;
    fields text[];
    key_name text;
BEGIN
    IF TG_TABLE_SCHEMA<>'catalog' THEN RAISE EXCEPTION 'Неизвестная схема'; END IF;
    IF TG_TABLE_NAME='article' THEN
        key_name:='public_id';
        fields:=ARRAY['public_id','brand','code','category','name','lifecycle','order_row','category_code'];
        IF TG_OP='DELETE' OR (TG_OP='UPDATE' AND OLD.public_id IS DISTINCT FROM NEW.public_id) THEN
            RAISE EXCEPTION 'Сохраните постоянный идентификатор артикула. Используйте архивирование';
        END IF;
    ELSIF TG_TABLE_NAME='category' THEN
        key_name:='code';
        fields:=ARRAY['code','parent','name','name_ru'];
    ELSE
        RAISE EXCEPTION 'Неизвестная таблица';
    END IF;
    IF TG_OP<>'INSERT' THEN
        SELECT jsonb_object_agg(key,value) INTO before_row FROM jsonb_each(to_jsonb(OLD)) WHERE key=ANY(fields);
    END IF;
    IF TG_OP<>'DELETE' THEN
        SELECT jsonb_object_agg(key,value) INTO after_row FROM jsonb_each(to_jsonb(NEW)) WHERE key=ANY(fields);
    END IF;
    INSERT INTO audit.change_log(entity,action,record_key,old_values,new_values)
    VALUES(TG_TABLE_NAME,TG_OP,coalesce(after_row,before_row)->>key_name,before_row,after_row);
    RETURN NULL;
END $$;
REVOKE ALL ON FUNCTION audit.catalog_write() FROM PUBLIC;
CREATE TRIGGER record_article AFTER INSERT OR UPDATE OR DELETE ON catalog.article
FOR EACH ROW EXECUTE FUNCTION audit.catalog_write();
CREATE TRIGGER record_category AFTER INSERT OR UPDATE OR DELETE ON catalog.category
FOR EACH ROW EXECUTE FUNCTION audit.catalog_write();
