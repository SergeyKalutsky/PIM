-- Одна транзакция с проверками pg_cross_tasks.install. Задача не изменяет кросс.
CREATE TABLE catalog.cross_task (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    public_id text NOT NULL REFERENCES catalog.article(public_id),
    kind text NOT NULL CHECK (kind IN ('add','remove')),
    label text NOT NULL CHECK (char_length(label)<=100 AND (kind='remove' OR btrim(label)<>'')),
    value text NOT NULL CHECK (char_length(value)<=100 AND btrim(value)<>''),
    number_id bigint REFERENCES catalog.article_number(id),
    number_rev integer,
    comment text CHECK (char_length(comment)<=1000),
    created_by text NOT NULL CHECK (btrim(created_by)<>''),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    closed_by text,
    closed_at timestamptz,
    result text CHECK (char_length(result)<=1000),
    CONSTRAINT cross_task_number CHECK (
        (kind='add' AND number_id IS NULL AND number_rev IS NULL) OR
        (kind='remove' AND number_id IS NOT NULL AND number_rev IS NOT NULL AND number_rev>0)
    ),
    CONSTRAINT cross_task_closure CHECK (
        (closed_at IS NULL AND closed_by IS NULL AND result IS NULL) OR
        (closed_at IS NOT NULL AND closed_by IS NOT NULL AND btrim(closed_by)<>'')
    )
);
CREATE INDEX cross_task_card ON catalog.cross_task(public_id,id);
CREATE INDEX cross_task_open ON catalog.cross_task(id) WHERE closed_at IS NULL;

REVOKE ALL ON catalog.cross_task FROM PUBLIC, gs_pim_app;
GRANT SELECT, INSERT(public_id,kind,label,value,number_id,number_rev,comment,created_by),
      UPDATE(closed_by,closed_at,result) ON catalog.cross_task TO gs_pim_app;

CREATE FUNCTION audit.cross_task_write() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog AS $$
DECLARE
    actor_name text := nullif(current_setting('pim.actor',true),'');
    fields text[] := ARRAY['id','public_id','kind','label','value','number_id','number_rev',
                           'created_by','created_at','closed_by','closed_at'];
    before_row jsonb;
    after_row jsonb;
BEGIN
    IF TG_RELID<>'catalog.cross_task'::regclass OR actor_name IS NULL THEN
        RAISE EXCEPTION 'Не удалось определить задачу или автора';
    END IF;
    IF TG_OP='INSERT' THEN
        IF NEW.created_by IS DISTINCT FROM actor_name OR NEW.closed_at IS NOT NULL THEN
            RAISE EXCEPTION 'Для новой задачи укажите действующего сотрудника и оставьте задачу открытой';
        END IF;
        IF NEW.kind='remove' THEN
            -- Зафиксировать именно подтверждённую связь, которую видел автор задачи.
            PERFORM 1 FROM catalog.article_number n
            WHERE n.id=NEW.number_id AND n.public_id=NEW.public_id
              AND n.kind='aftermarket' AND n.status='confirmed' AND n.rev=NEW.number_rev
              AND n.label=NEW.label AND n.value=NEW.value
            FOR UPDATE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Кросс не подтверждён, изменился или относится к другой карточке';
            END IF;
        END IF;
    ELSIF TG_OP='UPDATE' THEN
        IF OLD.closed_at IS NOT NULL OR NEW.closed_at IS NULL OR NEW.closed_by IS DISTINCT FROM actor_name
           OR (OLD.id,OLD.public_id,OLD.kind,OLD.label,OLD.value,OLD.number_id,OLD.number_rev,
               OLD.comment,OLD.created_by,OLD.created_at) IS DISTINCT FROM
              (NEW.id,NEW.public_id,NEW.kind,NEW.label,NEW.value,NEW.number_id,NEW.number_rev,
               NEW.comment,NEW.created_by,NEW.created_at) THEN
            RAISE EXCEPTION 'Разрешено только однократное закрытие задачи без изменения заявки';
        END IF;
        SELECT jsonb_object_agg(key,value) INTO before_row
        FROM jsonb_each(to_jsonb(OLD)) WHERE key=ANY(fields);
    ELSE
        RAISE EXCEPTION 'Неизвестная операция с задачей';
    END IF;
    -- Текст задания и результата остаётся только в карточке задачи.
    SELECT jsonb_object_agg(key,value) INTO after_row
    FROM jsonb_each(to_jsonb(NEW)) WHERE key=ANY(fields);
    INSERT INTO audit.change_log(entity,action,record_key,actor,old_values,new_values)
    VALUES('cross_task',TG_OP,NEW.public_id,actor_name,before_row,after_row);
    RETURN NULL;
END $$;
REVOKE ALL ON FUNCTION audit.cross_task_write() FROM PUBLIC;
CREATE TRIGGER record_cross_task AFTER INSERT OR UPDATE ON catalog.cross_task
FOR EACH ROW EXECUTE FUNCTION audit.cross_task_write();
CREATE TRIGGER keep_cross_tasks BEFORE DELETE OR TRUNCATE ON catalog.cross_task
FOR EACH STATEMENT EXECUTE FUNCTION audit.reject_erasure();

CREATE OR REPLACE VIEW audit.entries AS
SELECT id,date_trunc('milliseconds',stamp) AS stamp,coalesce(actor,db_actor) AS actor,
       coalesce(route,source) AS source,batch::text AS batch,entity,action,
       CASE WHEN entity IN ('article','category','article_number','article_spec','article_details','cross_task')
            THEN 'pim' ELSE 'access' END AS area,
       jsonb_strip_nulls(jsonb_build_object('key',record_key,'login',coalesce(new_values,old_values)->>'login',
                       'code',coalesce(new_values,old_values)->>'code',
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
