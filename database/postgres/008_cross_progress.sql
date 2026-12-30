-- Одна общая отметка по каждому артикулу. Права и ревизию карточки проверяет панель.
CREATE TABLE catalog.cross_progress (
    public_id text PRIMARY KEY REFERENCES catalog.article(public_id),
    checked boolean NOT NULL DEFAULT false,
    notes text NOT NULL DEFAULT '',
    CONSTRAINT cross_progress_notes_length CHECK (char_length(notes)<=1000)
);

REVOKE ALL ON catalog.cross_progress FROM PUBLIC, gs_pim_app;
GRANT SELECT, INSERT(public_id,checked,notes), UPDATE(checked,notes)
    ON catalog.cross_progress TO gs_pim_app;

CREATE FUNCTION audit.cross_progress_write() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog AS $$
DECLARE
    actor_name text := nullif(current_setting('pim.actor',true),'');
    before_row jsonb;
    after_row jsonb;
BEGIN
    IF TG_RELID<>'catalog.cross_progress'::regclass OR actor_name IS NULL THEN
        RAISE EXCEPTION 'Не удалось определить автора проверки кроссов';
    END IF;
    -- Содержимое примечания не должно попадать даже в исходную запись журнала.
    after_row:=jsonb_build_object('checked',NEW.checked);
    IF TG_OP='UPDATE' THEN
        IF OLD.public_id IS DISTINCT FROM NEW.public_id THEN
            RAISE EXCEPTION 'Нельзя перенести отметку проверки на другой артикул';
        END IF;
        before_row:=jsonb_build_object('checked',OLD.checked);
        IF OLD.notes IS DISTINCT FROM NEW.notes THEN
            after_row:=after_row||jsonb_build_object('notes_changed',true);
        END IF;
    ELSIF TG_OP='INSERT' AND NEW.notes<>'' THEN
        after_row:=after_row||jsonb_build_object('notes_changed',true);
    END IF;
    INSERT INTO audit.change_log(entity,action,record_key,actor,old_values,new_values)
    VALUES('article_details',TG_OP,NEW.public_id,actor_name,before_row,after_row);
    RETURN NULL;
END $$;
REVOKE ALL ON FUNCTION audit.cross_progress_write() FROM PUBLIC;
CREATE TRIGGER record_cross_progress AFTER INSERT OR UPDATE ON catalog.cross_progress
FOR EACH ROW EXECUTE FUNCTION audit.cross_progress_write();
CREATE TRIGGER keep_cross_progress BEFORE DELETE OR TRUNCATE ON catalog.cross_progress
FOR EACH STATEMENT EXECUTE FUNCTION audit.reject_erasure();
