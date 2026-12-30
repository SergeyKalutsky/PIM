-- Обновление справочника без выдачи новых прав сотрудникам или ролям.
INSERT INTO accounts.permissions AS p(code,section,label,enabled)
VALUES (%s,'Администрирование',%s,true)
ON CONFLICT (code) DO UPDATE SET section=excluded.section, label=excluded.label
WHERE (p.section,p.label) IS DISTINCT FROM (excluded.section,excluded.label);
