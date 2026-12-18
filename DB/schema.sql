-- ===========================================================================
-- DB/schema.sql — 테이블 DDL (로컬 Postgres · Supabase 공용)
-- 근거: docs/2_TECH_SPEC.md §2.6 데이터 모델 (+ M2 권고: members.prev_group 추가)
--
-- 적용(로컬):   psql "$DATABASE_URL" -f DB/schema.sql
--   또는 psql -h localhost -U dev -d groupingdb -f DB/schema.sql
-- 적용(Supabase, M6): MCP execute_sql 또는 SQL Editor 로 이 파일 실행
--
-- 주의:
--   * owner_id 는 Supabase 유저 UUID 를 담되 FK 를 두지 않는다
--     (로컬엔 auth 스키마가 없으므로 로컬·Supabase 공용으로 쓰기 위함).
--   * RLS 정책은 여기 두지 않고 DB/policies_supabase.sql 에 분리(M6에서 Supabase 적용).
-- ===========================================================================

-- gen_random_uuid() 사용을 위해 필요(Supabase 는 기본 제공, 로컬은 명시).
create extension if not exists pgcrypto;

-- ---------------------------------------------------------------------------
-- members : 인적사항 + 산출된 출석률 (M1 parse_and_merge 레코드의 영속 형태)
--   레코드 키 매핑: name, gender, age, birth_year, attendance_rate, prev_group
-- ---------------------------------------------------------------------------
create table if not exists members (
  id              uuid primary key default gen_random_uuid(),
  owner_id        uuid    not null,          -- Supabase 유저 UUID (FK 없음)
  name            text    not null,          -- 병합 키(이름)
  gender          text,                      -- 'M' | 'F' | null
  birth_year      int,                       -- 생년(나이 계산 보조)
  age             int,                       -- 나이
  grade           text,                      -- (선택) 학년 — M1 미채움, 기본 null
  attendance_rate numeric,                   -- 0.0 ~ 1.0 (출석부에서 산출)
  prev_group      text,                      -- 작년(이전) 조. M2 권고로 추가(엔진 1차 시드)
  active          boolean not null default true,
  created_at      timestamptz not null default now(),
  -- 소유자별 이름은 유일(재업로드 시 upsert 키). 동명이인은 MVP 한계(PRD §1.10).
  constraint members_owner_name_key unique (owner_id, name)
);
create index if not exists members_owner_id_idx on members (owner_id);

-- ---------------------------------------------------------------------------
-- groupings : 한 번의 조편성 실행(메타). M2 assign_groups 출력의 요약을 저장
--   score   <- result["cost"]      (낮을수록 균형 좋음)
--   params  <- {weights, seed, cost_breakdown}  (jsonb)
-- ---------------------------------------------------------------------------
create table if not exists groupings (
  id          uuid primary key default gen_random_uuid(),
  owner_id    uuid    not null,
  num_groups  int     not null,
  params      jsonb,
  score       numeric,                       -- 최종 비용(cost)
  created_at  timestamptz not null default now()
);
create index if not exists groupings_owner_id_idx on groupings (owner_id);

-- ---------------------------------------------------------------------------
-- grouping_assignments : 조편성 실행의 멤버↔조 배정(1-기반 group_no)
--   group_no <- result["assignment"][i]  (입력 멤버 순서 1:1)
-- ---------------------------------------------------------------------------
create table if not exists grouping_assignments (
  id          uuid primary key default gen_random_uuid(),
  grouping_id uuid not null references groupings(id) on delete cascade,
  owner_id    uuid not null,                 -- 소유자 범위 쿼리 편의를 위해 중복 보유
  member_id   uuid not null references members(id) on delete cascade,
  group_no    int  not null
);
create index if not exists grouping_assignments_grouping_idx
  on grouping_assignments (grouping_id);
create index if not exists grouping_assignments_owner_idx
  on grouping_assignments (owner_id);
