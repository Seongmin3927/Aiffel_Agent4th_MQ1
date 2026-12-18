# 4. FINAL CHECKLIST — 최종 프로젝트 체크리스트

> MVP 완료 판정용. 배포 전 전부 확인.
> 최종 수정: 2026-12-18 · 관련: [1_PRD.md](1_PRD.md) · [3_WORK_UNITS.md](3_WORK_UNITS.md)

---

## A. 기능 (PRD FR 대응)
- [x] 이메일/비밀번호 **회원가입** 동작 (FR-1) *(M4: `auth.signup`+정책. M5: `/signup` 폼. **M6: 공개 URL에서 라이브 Supabase 계정 생성·로그인 왕복 확인**)*
- [x] **로그인 / 로그아웃** 동작 (FR-1) *(M4: `auth.login`/쿠키/`logout`. M5: 폼 플로우. **M6: 공개 URL에서 라이브 로그인→세션 쿠키 왕복 통과**)*
- [x] 비로그인 시 `/members` `/upload` `/grouping` **접근 차단** (FR-2) *(M4: 의존성·`/whoami` 테스트. **M5: 전 데이터 라우트에 `get_current_user_or_redirect` 적용, 미인증 303 `/login` test_web 통과**)*
- [x] **.xlsx 업로드** 파싱 성공 (FR-3) *(M1: 파서. **M5: `/upload` 더미 .xlsx 2종 업로드→명단 44명 표시 test_web 통과**)*
- [x] **.csv 업로드** 파싱 성공 (FR-3) *(M1: csv 지원. **M5: `/upload` 가 csv bytes 경로 처리(필수컬럼 누락 csv 거부 test_web 통과)**)*
- [x] 인적사항+출석부 **이름 기준 병합 + 출석률 산출** (FR-4) *(M1: `parse_and_merge`. **M5: `/upload`→`upsert_members`, `/members` 에 출석률 표시**)*
- [x] 필수 컬럼 누락/잘못된 파일 → **명확한 오류 안내** (FR-5) *(M1: 예외 4종. **M5: `/upload` 가 ParsingError 를 저장 전 잡아 한국어 안내(멤버 0 저장) test_web 통과**)*
- [x] 조 개수 입력 → **편성 초안 생성** (FR-6) *(M2: `assign_groups`. **M5: GET/POST `/grouping` 폼·실행·결과 렌더 test_web 통과**)*
- [x] 성비·출석률·나이 **균형 반영** (FR-7) *(M2: 정규화 비용함수+swap(무작위 대비 편차 감소 검증). **M5: `/grouping` 이 엔진 호출로 결합**)*
- [x] **이전 조원 중복 최소화** 반영(재실행 시 중복 쌍 감소) (FR-7, FR-9) *(M2: P로 쌍 수 감소. **M5: 재실행 시 `build_prev_pairs_from_db`→`assign_groups(prev_pairs=P)`, 1회 실행 후 P 비어있지 않음 test_web 통과**)*
- [x] **조별 통계**(인원·성비·평균 출석률·평균 나이) 표시 (FR-8) *(M2: `stats[]`. **M5: 결과 화면 조별 카드에 인원·성비·평균 출석률·평균 나이 렌더 test_web 통과**)*
- [x] 편성 결과 **저장** 및 다음 실행에 "이전 조"로 반영 (FR-9) *(**M5: `/grouping` 이 `save_grouping` 저장→재실행 시 직전 편성 P 반영, groupings 2건 test_web 통과**)*
- [x] 사용자는 **자기 데이터만** 조회 (FR-10) *(**M5: 전 라우트 `owner_id` 범위, 타 소유자 `/grouping/{id}` → 404·B 명단 0명 test_web 통과**)*

## B. 보안 · 개인정보 (NFR §1.7-A) — 희생 금지
> 각 항목에 **확인 방법**을 함께 둔다. 기능은 MVP라도 **보안은 꼼꼼히 검증**한다.
- [x] 비밀번호는 **Supabase가 해시 저장**(앱이 평문 저장/로그 안 함)
  - 확인: 가입·로그인 코드/DB/서버 로그에 평문 비밀번호가 없는지 점검, 네트워크 응답·쿠키에 비밀번호 미포함. *(M4: 인증을 Supabase REST에 위임, 앱은 비밀번호를 저장·로깅하지 않음. **M5: 폼 핸들러도 비번을 저장·로깅하지 않고 템플릿에 되돌려 넣지 않음**)*
- [x] **비밀번호 길이·복잡도 정책** 적용 *(M4: `validate_password`(최소 8자+영문+숫자). **M5: `/signup` 가 정책 위반 메시지를 폼에 안내** — Supabase Auth 측 정책 일치 설정은 사용자/배포 시)*
  - 확인: 너무 짧은/단순한 비밀번호로 가입 시도 → 거부 안내. Supabase Auth 설정과 앱 측 검증이 일치.
- [x] 세션 쿠키 **httpOnly + SameSite**(배포 시 **Secure**) *(M4: `set_auth_cookies` httpOnly·SameSite=Lax·production Secure 분기. M5: 폼 재사용·E2E 쿠키 왕복. **M6: 배포 `APP_ENV=production`→쿠키 Secure 적용, 공개 URL 로그인 세션 왕복 통과**)*
  - 확인: 로그인 후 DevTools→Application→Cookies에서 HttpOnly·SameSite(프로덕션 Secure) 플래그 확인. JS `document.cookie`로 토큰이 보이지 않음.
- [x] **앱 레벨 소유자 필터**: 모든 데이터 쿼리에 `owner_id` 범위 강제 *(**M5: 전 데이터 라우트가 `owner_id = Depends(get_current_user_or_redirect)` 로 M3 리포지토리 호출 — §G-4 실동작 테스트 통과**)*
  - 확인: 두 계정으로 각각 업로드 → 한 계정이 다른 계정의 `members`/`grouping/{id}`를 직접 URL/요청해도 조회·수정 불가(빈 결과/403/404). → 실동작 테스트는 §G-4.
- [x] **`service_role` 키가 클라이언트/템플릿/저장소에 노출되지 않음**(공개물엔 anon 키만) *(M4: `auth.py`는 anon 키·`SUPABASE_JWT_SECRET`만 서버 사용. **M5: `front/`·`back/main.py` 에 `service_role`/`JWT_SECRET`/토큰 하드코딩 없음(grep 미검출), 템플릿에 키 미노출**)*
  - 확인: 렌더된 HTML·정적 JS·git 저장소에서 `service_role`/`JWT_SECRET` 검색 → 미검출. 템플릿·클라이언트에는 anon 키만.
- [x] 업로드 **확장자·용량·스키마 검증** 적용 *(**M5: `/upload` 가 파일 2개 필수·용량 상한(5MB)·빈 파일 선제 거부, 파서가 확장자/매직바이트·필수 컬럼(스키마) 검증 → 저장 전 거부 test_web 통과**)*
  - 확인: 허용 외 확장자·초대형·필수 컬럼 없는 파일 업로드 → 저장·파싱 **전**에 거부 안내.
- [x] **`.env` / `DATABASE_URL`이 git에 커밋되지 않음**(`.env.example`만 존재) *(M5: `.env.example`만. **M6: 커밋 `77a3447` 전 `git check-ignore`로 `.env`·`.mcp.json`·`dev.db` 미추적 확인, 스테이징에 민감파일 0건**)*
  - 확인: `git ls-files`에 `.env` 없음, `git check-ignore .env` 매칭. 토큰이 든 `.mcp.json`도 미추적.
- [x] 개인정보/토큰이 **URL·로그에 남지 않음** *(M4: 토큰 쿠키 전달·미로깅. **M5: 모든 인증/데이터 라우트가 폼 POST(쿼리스트링 미사용), 업로드 완료만 `?uploaded=1`(PII 아님), 라우트에서 토큰/PII 로깅 없음**)*
  - 확인: 토큰·이메일·비밀번호를 쿼리스트링에 싣지 않고 폼 POST 사용. 서버 로그에 토큰/PII 미출력.

## C. 데이터
- [x] Postgres에 `DB/schema.sql` 적용(테이블 3종 생성) *(M3: SQL 완성. **M6: Supabase Postgres에 적용, read-only MCP로 3종 `rls_enabled=true` 검증**. 로컬 Postgres는 이 PC psycopg DLL 차단으로 미기동 — Supabase로 대체; [M3](progress/M3_db_handoff.md))*
- [x] 샘플 데이터로 업로드→편성→저장 **왕복 검증** *(M3: SQLite CRUD 왕복. M5: 라우트 E2E. **M6: 공개 URL에서 Supabase Postgres에 44명 적재→6조 편성→저장 왕복 통과**)*
- [ ] 동명이인/빈 값 등 **엣지 입력에 앱이 죽지 않음**(안내/그레이스풀 처리) *(M1 파서·M2 엔진·M3 `unique(owner_id,name)`/None 허용 — 라우트 안내는 M5)*
- [x] **소유자 범위 CRUD 동작**(앱레벨 `owner_id` 필터) *(M3: 가짜 owner A·B 격리 테스트 통과 — §B 소유자필터·§G-4 실동작의 DB계층 토대)*

## D. 배포 · 이식 (Render + Supabase)
- [x] `git init` 및 GitHub repo 연결, **민감파일 미포함** 커밋 *(M6: `77a3447` push → [Seongmin3927/Aiffel_Agent4th_MQ1](https://github.com/Seongmin3927/Aiffel_Agent4th_MQ1). `.env`·`.mcp.json`·`dev.db`·`*.xlsx` 추적 제외 재확인 후 커밋)*
- [x] Render Web Service 생성(Build/Start 명령) *(M6: `render.yaml` Blueprint. Build `pip install -r requirements.txt`, Start `uvicorn back.main:app --host 0.0.0.0 --port $PORT`, `/healthz` 헬스체크. Render MCP 미연결 → 대시보드 Blueprint)*
- [x] **Supabase에 `schema.sql` 적용 + `policies_supabase.sql`(RLS) 적용** *(M6: 적용 후 read-only MCP `list_tables` 로 3종 테이블 **`rls_enabled=true`** 독립 검증)*
- [x] (로컬 데이터 있으면) **Supabase로 마이그레이션** *(M6: 로컬은 SQLite 데모뿐이라 마이그레이션 불요 → 공개 URL에서 재업로드로 Supabase에 44명 적재)*
- [x] Render env `DATABASE_URL`=Supabase, `APP_ENV=production`, 쿠키 `secure=True` *(M6: `DATABASE_URL`=Supabase Session pooler(`postgresql+psycopg://`, 5432/IPv4), `APP_ENV=production`→`back/auth.py` 쿠키 Secure 자동)*
- [x] **공개 URL**에서 가입·로그인·업로드·편성 전 과정 동작 *(M6: https://aiffel-agent4th-mq1.onrender.com — 로그인→업로드(병합 44명)→Supabase 저장→6조 균형 편성→저장 E2E 통과)*
- [x] `/healthz` 200 *(M0: 로컬 기동 확인. **M6: Render 헬스체크 경로로 배포 검증**)*

## E. 문서 · 운영
- [x] `docs/` 5종 문서 존재 및 상호 링크 유효 *(M6: 5종 + `progress/` 핸드오프 M0~M6 존재, 갱신 완료)*
- [x] 루트 **`CLAUDE.md`** 존재(세션 시작 시 문서 선독 규칙)
- [x] `README.md`에 **로컬 실행 방법**(로컬 Postgres 포함) 기재
- [x] [3_WORK_UNITS.md](3_WORK_UNITS.md) 진행 상태표 최신화 *(M6: M0~M6 전 모듈 완료 반영)*

## F. 출시 전 하드닝 (NFR §1.7-B) — 실사용자 공개 전 필수
- [ ] **Supabase RLS 전면 적용** + 서버 권한 함수 최소 역할 + **advisor 점검**
- [ ] 키·토큰 **서버 전용 보관 재확인**, 노출 이력 시 **즉시 재발급**
- [ ] **이메일 확인 ON + 커스텀 SMTP** 연결
- [ ] **유출 비밀번호 차단(HIBP)** 활성화
- [ ] **CAPTCHA + rate limit** 적용
- [ ] **도메인·HTTPS·Site URL/리다이렉트 허용목록** 배포 주소로 설정
- [ ] **백업 · 로그/모니터링 · 개인정보 보관·파기 정책** 수립
- [ ] **무료 티어 한계**(콜드 스타트·한도) 인지 및 유료 이전 기준 마련

## G. 견고성 · 비정상 접근 · 오작동 대응 — MVP 필수 (F와 달리 "지금" 확인)
> 사용자가 **의도한 대로 쓰지 않아도** 앱이 죽지 않고 **명확히 대응**하는지 확인. 보안 인접 항목이라 꼼꼼히(각 항목이 곧 테스트 절차).

### G-1. 정상 흐름 스모크 (오작동 없이 도는가)
- [x] 가입→로그인→업로드(.xlsx/.csv)→조 개수 입력→편성→결과·통계까지 **오류·예외 없이** 완주 *(M5: test_web + 쿠키 E2E. **M6: 공개 URL https://aiffel-agent4th-mq1.onrender.com 에서 로그인→업로드(44명)→6조 편성→결과·통계 완주(500 없음)**)*
- [x] 재실행 시 이전 조 중복 감소 + **500/빈 화면 없음** *(M5: 재실행 2회·결과 렌더 test_web 통과, 500 없음)*
- [x] 콘솔·서버 로그에 **처리되지 않은 스택트레이스**가 남지 않음 *(M5: 파싱·k·소유자 예외를 라우트에서 모두 잡아 안내로 변환; test_web 전 케이스 500 없음)*

### G-2. 인증 비정상 접근 (네거티브 케이스)
- [x] **없는 아이디**로 로그인 → 앱 안 죽고 "이메일 또는 비밀번호가 올바르지 않습니다"류 **일반 메시지**(계정 존재 여부 노출 안 함) *(M5: 코드 검증. **M6: 공개 URL에 없는 계정 로그인 → "이메일 또는 비밀번호가 올바르지 않습니다." 일반 메시지·HTTP 401(500 아님) 라이브 확인**)*
- [x] **비밀번호 빈칸 / 이메일 빈칸**으로 로그인·가입 → 클라이언트+서버 **양쪽 검증**, 명확한 안내(서버 500 아님) *(M5: 템플릿 `required` + 서버측 빈값 검증 → 400 안내 test_web 통과)*
- [x] **틀린 비밀번호** → 일관된 거부(힌트·상세사유 노출 안 함) *(M5: 코드 검증. **M6: 공개 URL 라이브에서 없는 아이디와 동일한 단일 일반 메시지·401 로 일관 거부 확인**)*
- [x] **로그인 없이** `/members` `/upload` `/grouping` `/grouping/{id}` 를 **북마크/직접 URL 접근** → 로그인 리다이렉트 또는 401, **데이터 노출 0** *(M5: 4개 라우트 모두 303 `/login`·데이터 미노출 test_web 통과)*
- [x] **로그아웃 후** 뒤로가기/북마크로 보호 페이지 재접근 → **차단**(쿠키 삭제 반영) *(M5: POST `/logout` 가 `clear_auth_cookies` → 쿠키 없는 재접근은 303 `/login`(get_current_user_or_redirect))*
- [x] 위조·만료·손상된 토큰 쿠키 → 서명 검증 실패로 **차단(500 아님)** → `/login` *(M4: 위조/만료/손상/alg=none 토큰 거부 단위 테스트. **M5: 페이지 의존성 `get_current_user_or_redirect` 가 동일 검증으로 303 `/login`**)*

### G-3. 업로드·입력 엣지
- [x] 잘못된 확장자·빈 파일·깨진 xlsx·필수 컬럼 누락 → **저장 전 거부 + 안내**(앱 안 죽음) *(M1: 파서 예외. **M5: `/upload` 가 필수 컬럼 누락·빈/누락 파일·용량초과를 저장 전 400 안내(멤버 0) test_web 통과**)*
- [x] 조 개수 **0·음수·공백·인원보다 큰 값** → 검증 오류 안내(크래시·빈 조 없음) *(M2: 엔진 `ValueError`. **M5: `/grouping` 이 공백/비정수/0/-3/999 를 400 폼 안내로 변환(저장 0) test_web 파라미터화 통과**)*
- [x] 동명이인·빈 성별/나이·한쪽 파일에만 있는 이름 → **그레이스풀 처리**(§C와 연계) *(M1 병합·M2 None 방어. **M5: 명단/결과 템플릿이 성별·나이·출석률 결측을 '-' 로 렌더(크래시 없음)**)*

### G-4. 권한 격리 (소유자) — §B 소유자 필터의 실동작 테스트
- [x] 다른 사용자의 `grouping/{id}`·`members`를 **직접 URL/요청** → 조회·수정 불가(앱레벨 `owner_id` 필터; 이식 후 RLS로 2중 방어) *(M5: A 가 만든 `/grouping/{id}` 를 B 로 요청 → 404, B `/members` 0명 test_web 통과)*

---

## MVP 완료 판정
> **B(보안) 전 항목 ☑ + G-1·G-2·G-4(견고성·비정상 접근·권한 격리) ☑ + A의 FR-2·FR-6·FR-7·FR-8 ☑ + (D의 공개 URL 동작 또는 로컬 전 과정 동작) ☑** 이면 MVP Done.
> 배포·이식까지 시간이 부족하면 D는 로컬 데모로 대체 가능하나, **B·G(보안·비정상 접근)는 어떤 경우에도 전부 충족**. F는 실사용자 공개 전 반드시.
