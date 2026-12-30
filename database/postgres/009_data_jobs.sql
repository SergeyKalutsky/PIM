-- Общие задания сотрудникам по подборке артикулов GS.
CREATE TABLE catalog.data_job (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind text NOT NULL CHECK (kind IN ('cross','application')),
    title text NOT NULL CHECK (char_length(title) BETWEEN 1 AND 150 AND btrim(title)<>''),
    created_by text NOT NULL CHECK (btrim(created_by)<>''),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    closed_by text,
    closed_at timestamptz,
    result text CHECK (char_length(result)<=1000),
    CONSTRAINT data_job_closure CHECK (
        (closed_at IS NULL AND closed_by IS NULL AND result IS NULL) OR
        (closed_at IS NOT NULL AND closed_by IS NOT NULL AND btrim(closed_by)<>'')
    )
);
CREATE TABLE catalog.data_job_item (
    job_id bigint NOT NULL REFERENCES catalog.data_job(id),
    public_id text NOT NULL REFERENCES catalog.article(public_id),
    ordinal integer NOT NULL CHECK (ordinal>=1),
    done boolean NOT NULL DEFAULT false,
    PRIMARY KEY(job_id,public_id),
    UNIQUE(job_id,ordinal)
);
CREATE INDEX data_job_open ON catalog.data_job(kind,id) WHERE closed_at IS NULL;
CREATE INDEX data_job_card ON catalog.data_job_item(public_id,job_id);

REVOKE ALL ON catalog.data_job,catalog.data_job_item FROM PUBLIC,gs_pim_app;
GRANT SELECT, INSERT(kind,title,created_by), UPDATE(closed_by,closed_at,result)
    ON catalog.data_job TO gs_pim_app;
GRANT SELECT, INSERT(job_id,public_id,ordinal,done), UPDATE(done)
    ON catalog.data_job_item TO gs_pim_app;

CREATE FUNCTION audit.data_job_write() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog AS $$
DECLARE
    actor_name text := nullif(current_setting('pim.actor',true),'');
    entry_key text;
    before_row jsonb;
    after_row jsonb;
BEGIN
    IF actor_name IS NULL OR TG_OP NOT IN ('INSERT','UPDATE') THEN
        RAISE EXCEPTION 'Не удалось определить действие или автора задания';
    END IF;
    IF TG_RELID='catalog.data_job'::regclass THEN
        IF TG_OP='INSERT' THEN
            IF NEW.created_by IS DISTINCT FROM actor_name OR NEW.closed_at IS NOT NULL THEN
                RAISE EXCEPTION 'Создать открытое задание можно только от своего имени';
            END IF;
        ELSE
            IF OLD.closed_at IS NOT NULL OR NEW.closed_at IS NULL OR NEW.closed_by IS DISTINCT FROM actor_name
               OR (OLD.id,OLD.kind,OLD.title,OLD.created_by,OLD.created_at) IS DISTINCT FROM
                  (NEW.id,NEW.kind,NEW.title,NEW.created_by,NEW.created_at) THEN
                RAISE EXCEPTION 'Задание можно только один раз закрыть от своего имени';
            END IF;
            before_row:=jsonb_build_object('job_id',OLD.id,'kind',OLD.kind,'closed',false);
        END IF;
        entry_key:=NEW.id::text;
        after_row:=jsonb_build_object('job_id',NEW.id,'kind',NEW.kind,'closed',NEW.closed_at IS NOT NULL);
    ELSIF TG_RELID='catalog.data_job_item'::regclass THEN
        -- Блокировка заголовка не даёт закрыть задание одновременно с правкой позиции.
        PERFORM 1 FROM catalog.data_job WHERE id=NEW.job_id AND closed_at IS NULL FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Изменять можно только открытое задание';
        END IF;
        IF TG_OP='UPDATE' THEN
            IF (OLD.job_id,OLD.public_id,OLD.ordinal) IS DISTINCT FROM
               (NEW.job_id,NEW.public_id,NEW.ordinal) THEN
                RAISE EXCEPTION 'Нельзя заменить или перенести позицию задания';
            END IF;
            before_row:=jsonb_build_object('job_id',OLD.job_id,'ordinal',OLD.ordinal,'done',OLD.done);
        END IF;
        entry_key:=NEW.public_id;
        after_row:=jsonb_build_object('job_id',NEW.job_id,'ordinal',NEW.ordinal,'done',NEW.done);
    ELSE
        RAISE EXCEPTION 'Неизвестный источник задания';
    END IF;
    -- Свободный текст заголовка и результата в журнал не передаём.
    INSERT INTO audit.change_log(entity,action,record_key,actor,old_values,new_values)
    VALUES(TG_TABLE_NAME,TG_OP,entry_key,actor_name,before_row,after_row);
    RETURN NULL;
END $$;
REVOKE ALL ON FUNCTION audit.data_job_write() FROM PUBLIC;
CREATE TRIGGER record_data_job AFTER INSERT OR UPDATE ON catalog.data_job
FOR EACH ROW EXECUTE FUNCTION audit.data_job_write();
CREATE TRIGGER record_data_job_item AFTER INSERT OR UPDATE ON catalog.data_job_item
FOR EACH ROW EXECUTE FUNCTION audit.data_job_write();
CREATE TRIGGER keep_data_job BEFORE DELETE OR TRUNCATE ON catalog.data_job
FOR EACH STATEMENT EXECUTE FUNCTION audit.reject_erasure();
CREATE TRIGGER keep_data_job_item BEFORE DELETE OR TRUNCATE ON catalog.data_job_item
FOR EACH STATEMENT EXECUTE FUNCTION audit.reject_erasure();

CREATE OR REPLACE VIEW audit.entries AS
SELECT id,date_trunc('milliseconds',stamp) AS stamp,coalesce(actor,db_actor) AS actor,
       coalesce(route,source) AS source,batch::text AS batch,entity,action,
       CASE WHEN entity IN ('article','category','article_number','article_spec','article_details','cross_task','data_job','data_job_item')
            THEN 'pim' ELSE 'access' END AS area,
       jsonb_strip_nulls(jsonb_build_object('key',record_key,'login',coalesce(new_values,old_values)->>'login',
                       'code',coalesce(new_values,old_values)->>'code',
                       'job_id',CASE WHEN entity IN ('data_job','data_job_item') THEN new_values->>'job_id' END,
                       'task_id',CASE WHEN entity='cross_task' THEN new_values->>'id' END,
                       'number_id',CASE WHEN entity='article_number' THEN new_values->>'id' END,
                       'characteristic',CASE WHEN entity='article_spec' THEN new_values->>'characteristic' END,
                       'category_code',CASE WHEN entity='article_spec' THEN new_values->>'category_code' END)) AS record_key,
       coalesce((SELECT jsonb_object_agg(k,jsonb_build_array(old_values->k,new_values->k))
                 FROM jsonb_object_keys(coalesce(old_values,'{}')||coalesce(new_values,'{}')) AS keys(k)
                 WHERE (old_values->k) IS DISTINCT FROM (new_values->k)),'{}') AS changes
FROM audit.change_log
UNION ALL
SELECT -id,date_trunc('milliseconds',stamp),actor,source,batch,entity,action,'access',record_key,changes
FROM audit.access_archive;
