-- Установка после 005 в транзакции pg_setup. Только открытый для читателей карточки текст GS.
ALTER TABLE catalog.article ADD COLUMN card_comment text
    CONSTRAINT card_comment_length CHECK (char_length(card_comment) BETWEEN 1 AND 1000);
GRANT INSERT(card_comment), UPDATE(card_comment) ON catalog.article TO gs_pim_app;

-- Сохраняем перечень полей из 001 и добавляем комментарий к той же записи истории.
CREATE OR REPLACE FUNCTION audit.catalog_write() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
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
        fields:=ARRAY['public_id','brand','code','category','name','lifecycle','order_row','category_code','card_comment'];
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
