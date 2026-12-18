-- ===========================================================================
-- DB/policies_supabase.sql — Row Level Security(RLS) 정책 (Supabase 전용)
-- 근거: docs/2_TECH_SPEC.md §2.7 접근 통제 / §2.11 보안 설계
--
-- ⚠ 이 파일은 "Supabase 이식(M6)에서만" 적용한다. 로컬 Postgres 에는 적용하지 않는다
--    (로컬엔 auth.uid() 함수가 없고, 앱 레벨 owner_id 필터로 1차 방어).
-- 적용(M6): schema.sql 적용 뒤, MCP execute_sql 또는 SQL Editor 로 이 파일 실행.
--
-- 동작: 각 테이블에서 owner_id = auth.uid() 인 행만 접근/기록 허용.
--   서버가 로그인 유저의 access_token(JWT) 으로 Supabase 에 접속할 때 auth.uid() 가
--   그 유저의 UUID 가 되어, 다른 소유자의 행은 조회·수정·삭제·삽입이 모두 차단된다
--   (앱 레벨 필터에 더해지는 2중 방어 — 실사용 공개 전 필수, 체크리스트 §F).
-- ===========================================================================

-- --- members ---------------------------------------------------------------
alter table members enable row level security;
drop policy if exists "owner can all - members" on members;
create policy "owner can all - members" on members
  for all
  using      (owner_id = auth.uid())
  with check (owner_id = auth.uid());

-- --- groupings -------------------------------------------------------------
alter table groupings enable row level security;
drop policy if exists "owner can all - groupings" on groupings;
create policy "owner can all - groupings" on groupings
  for all
  using      (owner_id = auth.uid())
  with check (owner_id = auth.uid());

-- --- grouping_assignments --------------------------------------------------
alter table grouping_assignments enable row level security;
drop policy if exists "owner can all - grouping_assignments" on grouping_assignments;
create policy "owner can all - grouping_assignments" on grouping_assignments
  for all
  using      (owner_id = auth.uid())
  with check (owner_id = auth.uid());

-- 참고: service_role 키로 접속하면 RLS 를 우회한다. 따라서 service_role 는
--       서버 전용 관리작업에만 쓰고(클라이언트·템플릿·저장소 노출 금지, §보안원칙),
--       일반 데이터 쿼리는 로그인 유저의 JWT(anon 경로) 로 수행해 RLS 가 적용되게 한다.
