# 2. TECH SPEC — 기술 명세서

> 청년부 조편성 보조 웹앱 (MVP)
> 최종 수정: 2026-12-19 · 관련: [1_PRD.md](1_PRD.md)

---

## 2.1 기술 스택
| 영역 | 선택 | 비고 |
|------|------|------|
| 언어 | Python 3.11+ | |
| 백엔드 | **FastAPI** + Uvicorn | API + 템플릿 서빙 겸용 |
| 프론트 | **Jinja2 템플릿 + 바닐라 JS** | "가벼운 FE" 방침, 단일 서비스 |
| 데이터 파싱 | **pandas**, openpyxl | .xlsx/.csv |
| DB 접근 | **SQLAlchemy 2.0 + psycopg** | `DATABASE_URL`로 접속 → 이식 가능 |
| DB | **로컬 Postgres(1단계) → Supabase Postgres(2단계)** | 둘 다 Postgres, URL 교체로 이식 |
| 인증 | **Supabase Auth (GoTrue)** 위임 | 처음부터 클라우드, 이메일/비밀번호 |
| 배포 | **Render** (GitHub 연동) | 2단계 |
| 운영 | **MCP 우선 / CLI 보조** | Render·Supabase 프로비저닝·관리 |

## 2.2 운영 원칙 — MCP 우선
- Render·Supabase 작업(프로젝트/테이블/정책/배포 설정)은 **MCP 도구 우선**, 불가피할 때만 **CLI**. (D7)
- 본 세션에 **Supabase MCP** 연결됨(`list_tables`, `execute_sql`, `get_advisors`, `get_project_url`, `get_publishable_keys` 등). **Render MCP** 연결 여부는 작업 시 확인, 없으면 대시보드/CLI.
- DDL/정책은 **`DB/` 폴더에 SQL로 남겨** 버전관리(수작업 최소화, 로컬↔Supabase 재현).

## 2.3 아키텍처 개요
```
[브라우저]
   │  HTML 폼 / fetch (httpOnly 쿠키 자동 첨부)
   ▼
[FastAPI 단일 서비스]  (back/)
   ├─ 라우트: 페이지(Jinja2, front/) + API(JSON)
   ├─ 인증 의존성: 쿠키의 JWT 검증 (Supabase JWT Secret)  ──► [Supabase Auth · 클라우드]
   ├─ 업로드 파서 (pandas)
   ├─ 조편성 엔진 (휴리스틱)
   └─ DB 계층 (SQLAlchemy, DATABASE_URL)
        └──► [Postgres]  1단계: 로컬  →  2단계: Supabase Postgres
```
- **인증(Supabase, 클라우드)과 데이터 DB(로컬→Supabase)가 분리**됨. 둘을 잇는 키는 `owner_id`(= Supabase 유저 UUID).
- FE/BE 분리 안 함: FastAPI 한 서비스가 화면·API 제공 → Render 서비스 1개, CORS 불필요, 쿠키 인증 단순.

> 참고: "전부 로컬(인증 포함)"을 원하면 Supabase CLI의 로컬 스택(`supabase start`, 로컬 Postgres+Auth 도커)으로 바꿀 수 있으나, 현재 결정은 **인증=클라우드 Supabase, 데이터=로컬 Postgres**다.

## 2.4 폴더 구조
> **front / back / DB** 3분할. 별도 SPA가 아니라 `back/`(FastAPI)가 `front/` 자산을 서빙하는 단일 서비스.
```
AIFFEL_project4/
├─ CLAUDE.md
├─ docs/                      # 계획 문서 5종
├─ front/                     # 프론트엔드 (서버 렌더링 자산)
│  ├─ templates/              # Jinja2: login, signup, upload, grouping, result
│  └─ static/                 # css, js
├─ back/                      # 백엔드 (FastAPI)
│  ├─ main.py                 # 엔트리(앱, 템플릿·static 마운트, /healthz)
│  ├─ db.py                   # SQLAlchemy 엔진/세션 (DATABASE_URL)
│  ├─ auth.py                 # 가입/로그인/로그아웃, JWT 검증 의존성
│  ├─ parsing.py              # xlsx/csv 파싱·병합·검증
│  ├─ grouping.py             # 조편성 휴리스틱
│  └─ routes/                 # 라우트 모듈
├─ DB/                        # 데이터베이스
│  ├─ schema.sql              # 테이블 DDL (로컬·Supabase 공용)
│  ├─ policies_supabase.sql   # RLS 정책 (Supabase 이식 시 적용)
│  ├─ seed.sql                # (선택) 샘플/시드
│  └─ docker-compose.yml      # (선택) 로컬 Postgres 기동용
├─ requirements.txt
├─ .env.example
├─ .gitignore
└─ render.yaml                # (2단계) Render Blueprint
```

## 2.5 배포/이식 토폴로지
- **1단계(로컬)**: `uvicorn` + **로컬 Postgres**(설치 또는 `docker compose up`). 인증은 Supabase Auth(클라우드). `.env`의 `DATABASE_URL`=로컬.
- **2단계(배포·이식)**:
  1. GitHub push → **Render Web Service** 생성(MCP 우선).
  2. **Supabase 프로젝트에 `DB/schema.sql` 적용**(MCP `execute_sql`) + **`policies_supabase.sql`로 RLS 적용**.
  3. 로컬 데이터가 있으면 **Supabase로 마이그레이션**(pg_dump/psql 또는 재업로드).
  4. Render 환경변수의 `DATABASE_URL`을 **Supabase 접속 문자열**로 교체, `APP_ENV=production`.

## 2.6 데이터 모델 (Postgres — 로컬·Supabase 공용 DDL)
> `DB/schema.sql`. **로컬 DDL엔 `auth.users` FK를 두지 않는다**(로컬엔 auth 스키마 없음). `owner_id`는 Supabase 유저 UUID를 저장.
```sql
-- 멤버(인적사항 + 산출된 출석률)
create table members (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,            -- Supabase 유저 UUID (FK 없음: 로컬/Supabase 공용)
  name text not null,
  gender text,                       -- 'M' | 'F' | null
  birth_year int,                    -- 생년(나이 계산용)
  age int,                           -- 생년 없을 때 보조
  grade text,                        -- (선택) 학년
  attendance_rate numeric,           -- 0.0 ~ 1.0 (출석부에서 산출)
  active boolean not null default true,
  created_at timestamptz not null default now()
);
create index on members (owner_id);

create table groupings (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null,
  num_groups int not null,
  params jsonb,
  score numeric,                     -- 최종 비용(낮을수록 균형 좋음)
  created_at timestamptz not null default now()
);
create index on groupings (owner_id);

create table grouping_assignments (
  id uuid primary key default gen_random_uuid(),
  grouping_id uuid not null references groupings(id) on delete cascade,
  owner_id uuid not null,
  member_id uuid not null references members(id) on delete cascade,
  group_no int not null
);
```
> `gen_random_uuid()`는 `pgcrypto` 필요. 로컬: `create extension if not exists pgcrypto;` (Supabase는 기본 제공).

## 2.7 접근 통제 (소유자 범위)
- **로컬 단계(앱 레벨)**: 모든 조회/수정 쿼리에 **`where owner_id = :current_user` 강제**. 라우트는 인증 의존성에서 얻은 user id만 사용.
- **Supabase 이식 후(RLS)**: `DB/policies_supabase.sql` 적용. 예:
```sql
alter table members enable row level security;
create policy "owner can all" on members
  for all using (owner_id = auth.uid()) with check (owner_id = auth.uid());
-- groupings, grouping_assignments 동일
```
> 앱 레벨 필터는 MVP 필수. RLS는 이식 시 추가되는 2중 방어이며 **실사용 공개 전 필수**.

## 2.8 인증 설계 (Supabase Auth 위임 + httpOnly 쿠키)
- **회원가입**: `POST /signup` → Supabase Auth REST(`/auth/v1/signup`), anon 키. **MVP는 이메일 확인 OFF**. 비밀번호 **최소 길이+복잡도** 검증(앱 측 + Auth 설정).
- **로그인**: `POST /login` → `/auth/v1/token?grant_type=password` → `access_token`(JWT)·`refresh_token` → **httpOnly·Secure·SameSite=Lax 쿠키** 저장.
- **보호 라우트**: 쿠키 JWT를 **Supabase JWT Secret(HS256) 서명 검증** → `sub`(user id) 추출 → 이 값이 `owner_id`. 실패 시 `/login`.
- **로그아웃**: 쿠키 삭제.

> ⚠️ 쿠키 인증 → 상태변경(POST)에 CSRF 고려: SameSite=Lax 기본 + (여유 시) 폼 토큰.

## 2.9 API / 라우트 (초안)
| 메서드 | 경로 | 설명 | 인증 |
|--------|------|------|------|
| GET | `/` | 랜딩/대시보드 | - |
| GET | `/signup`, `/login` | 폼 페이지 | - |
| POST | `/signup` | 가입 | - |
| POST | `/login` | 로그인(쿠키 발급) | - |
| POST | `/logout` | 로그아웃 | ✅ |
| GET | `/members` | 현재 명단 | ✅ |
| POST | `/upload` | 업로드·파싱·**현재 명단 교체** 저장 | ✅ |
| GET/POST | `/grouping` | 편성 화면 / 실행 | ✅ |
| GET | `/grouping/{id}` | 편성 결과·통계 | ✅ |
| GET | `/healthz` | 헬스체크 | - |

### 출석률 산정 (통계 기술, 2026-12-19 변경 — 출석률 과소평가·왜곡 방지)
- **실제 진행된 주차만 분모에 포함**: 한 주차(열)에 아무도 출석하지 않았으면(그 열에 출석 True 가 하나도 없으면) 아직 진행되지 않은/빈 주차로 보고 분모에서 제외한다.
- **모임종류별 비율의 평균**: 모임종류(주일예배·오후모임·청년모임·조별모임 등)별로 `출석 / 진행된 주차` 비율을 구한 뒤 **종류 균등 평균**해 출석률로 쓴다.
- 공식: `출석률 = mean_i( 출석ᵢ / 진행된_주차ᵢ )` (0.0~1.0, 데이터 없으면 0.0).
- 구현: `back/parsing.py` 의 `parse_attendance`(모임종류별 집계) → `parse_and_merge`(종류 평균).

## 2.10 조편성 알고리즘 (휴리스틱)
**입력**: 멤버(성별·나이·출석률), 조 개수 `k`, 이전 편성의 "같은 조였던 쌍" 집합 `P`, 가중치.

**비용 함수** = 가중합(각 항목 정규화): `w_size`·조 크기 분산 + `w_gender`·성비 편차 + `w_att`·평균 출석률 분산 + `w_age`·평균 나이 분산 + `w_prev`·이전에도 같은 조였던 쌍 수.

**절차** (random-restart + local search):
1. 멤버를 k개 조에 무작위 균등 분배(후보 생성).
2. 여러 후보 반복 + 각 후보에서 **두 멤버 swap이 비용을 낮추면 교환**(로컬 탐색).
3. **최저 비용 후보** 선택 → `groupings`/`grouping_assignments` 저장.

**이전 조 참조**: 실행 시 해당 사용자의 **가장 최근 `groupings`**에서 쌍 집합 `P` 구성(없으면 `w_prev=0`).

## 2.11 보안 설계 — MVP vs 출시 전
| 항목 | MVP(구현) | 출시 전/이식 후 |
|------|-----------|----------------|
| 인증 | Supabase Auth 위임 | 동일 |
| 비밀번호 | 길이+복잡도 규칙 | + 유출 차단(HIBP) |
| 이메일 확인 | **OFF** | **ON + 커스텀 SMTP** |
| 봇 방어 | 없음 | CAPTCHA + rate limit |
| 세션 쿠키 | httpOnly+SameSite (배포 시 Secure) | 동일 |
| 소유자 통제 | **앱 레벨 필터**(owner_id) | **+ RLS(auth.uid())** |
| 키 관리 | anon=공개, service_role=서버전용, .env·DATABASE_URL 미커밋 | 유출 시 즉시 재발급, advisor 점검 |
| 도메인/URL | localhost | 자체 도메인·HTTPS·Site URL 허용목록 |
| 운영 | 무료 티어 | 백업·로그/모니터링·PII 보관·파기, 유료 이전 |

> 출시 전 항목은 [4_FINAL_CHECKLIST.md](4_FINAL_CHECKLIST.md) §F.

## 2.12 환경변수 (`.env.example`)
```
# DB (1단계 로컬 → 2단계 Supabase로 값만 교체)
DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/groupingdb
# 인증 (Supabase Auth, 처음부터 클라우드)
SUPABASE_URL=
SUPABASE_ANON_KEY=
SUPABASE_JWT_SECRET=
SUPABASE_SERVICE_ROLE_KEY=      # 꼭 필요한 관리작업 외 미사용. 노출 시 즉시 재발급
SESSION_SECRET=
APP_ENV=local                   # local | production
```
- `.gitignore`에 `.env`, 가상환경, 업로드 임시파일 포함. **`.env.example`만 커밋**.

## 2.13 로컬 실행 / 배포 절차 (요약)
**로컬(1단계)**
```powershell
# 1) 로컬 Postgres 기동 (택1: 로컬 설치 또는 Docker)
#    docker 예: docker compose -f DB/docker-compose.yml up -d
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
# .env 작성 (.env.example 참고). DB/schema.sql 을 로컬 DB에 적용
uvicorn back.main:app --reload
```
**배포·이식(2단계)**: `git init` → GitHub push → **(MCP 우선)** Render Web Service(Build: `pip install -r requirements.txt`, Start: `uvicorn back.main:app --host 0.0.0.0 --port $PORT`) → Supabase에 `schema.sql`+`policies_supabase.sql` 적용·데이터 마이그레이션 → Render env `DATABASE_URL`=Supabase, `APP_ENV=production`. 상세는 [3_WORK_UNITS.md](3_WORK_UNITS.md) W9.
