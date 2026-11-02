-- Process GPT 의 프로세스 데이터를 Ontological Studio 원천으로 내놓는 읽기 전용 표면.
-- Process GPT 의 Supabase DB(postgres)에서 슈퍼유저로 실행한다 (다시 실행해도 된다):
--
--   psql "postgresql://postgres:postgres@127.0.0.1:54322/postgres" \
--        -v tenant=tym -v ro_password="'…'" -f resources/processgpt/source.sql
--
-- - 한 테넌트(:tenant)의 행만, 지운 것은 빼고 보인다. 뷰는 소유자(postgres) 권한으로 읽으므로
--   RLS 대신 이 WHERE 가 경계다.
-- - 큰 원문·개인정보가 섞일 수 있는 JSON(정의 BPMN, 변수, 산출물, 로그, 피드백, 폼 HTML)은 내놓지 않는다.
-- - og_studio_ro 는 이 스키마의 뷰만 읽는다. public 의 테이블은 못 본다.
-- - supabase db reset 은 이것을 지운다(마이그레이션 밖) — 그때 다시 실행한다.
\set ON_ERROR_STOP on
BEGIN;
CREATE SCHEMA IF NOT EXISTS og_studio_src;

CREATE OR REPLACE VIEW og_studio_src.process_definition AS
SELECT d.id AS proc_def_id, d.name, d.description, d.type, d.owner, d.domain_id, d.mega_process_id, d.major_process_id,
       d.prod_version, d.visibility, COALESCE(d.is_draft, false) AS is_draft, d.saved_at
FROM public.proc_def d
WHERE d.tenant_id = :'tenant' AND NOT COALESCE(d.isdeleted, false);

CREATE OR REPLACE VIEW og_studio_src.process_instance AS
SELECT i.proc_inst_id, i.proc_inst_name, i.proc_def_id, i.status::text AS status, i.root_proc_inst_id, i.parent_proc_inst_id,
       i.proc_def_version, i.start_date, i.actual_start_date, i.end_date, i.due_date, i.updated_at
FROM public.bpm_proc_inst i
WHERE i.tenant_id = :'tenant' AND NOT COALESCE(i.is_deleted, false);

CREATE OR REPLACE VIEW og_studio_src.work_item AS
SELECT t.id::text AS work_item_id, t.proc_inst_id, t.root_proc_inst_id, t.proc_def_id, t.activity_id, t.activity_name,
       t.status::text AS status, t.username AS assignee, t.executor_dept_name AS department, t.tool,
       t.start_date, t.actual_start_date, t.end_date, t.due_date, t.duration, COALESCE(t.rework_count, 0) AS rework_count, t.updated_at
FROM public.todolist t
WHERE t.tenant_id = :'tenant';

CREATE OR REPLACE VIEW og_studio_src.form_definition AS
SELECT f.id AS form_id, f.proc_def_id, f.activity_id
FROM public.form_def f
WHERE f.tenant_id = :'tenant';

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'og_studio_ro') THEN
    CREATE ROLE og_studio_ro LOGIN NOINHERIT;
  END IF;
END $$;
ALTER ROLE og_studio_ro WITH LOGIN NOINHERIT NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :ro_password;
ALTER ROLE og_studio_ro SET statement_timeout = '30s';
GRANT CONNECT ON DATABASE postgres TO og_studio_ro;
GRANT USAGE ON SCHEMA og_studio_src TO og_studio_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA og_studio_src TO og_studio_ro;
COMMIT;
