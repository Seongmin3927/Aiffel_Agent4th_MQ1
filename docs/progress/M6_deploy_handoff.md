# M6 배포 + Supabase 이식 핸드오프

- 날짜 / 세션: 2026-12-18 / M6 (선행: M5)
- **배포 URL(공개)**: https://aiffel-agent4th-mq1.onrender.com
- **GitHub**: https://github.com/Seongmin3927/Aiffel_Agent4th_MQ1 (main, 배포 커밋 `77a3447`)
- **Supabase 프로젝트**: `kixbcsanyjvadgvcjqbu` (https://kixbcsanyjvadgvcjqbu.supabase.co)

## 완료한 것
- **git 첫 앱 커밋 + 공개 레포 push** (`77a3447`). 민감파일(`.env`·`.mcp.json`·`dev.db`·`*.xlsx`) **추적 제외 확인 후** 커밋.
- **Render Web Service 배포**(GitHub 연동, `render.yaml` Blueprint): Build `pip install -r requirements.txt`,
  Start `uvicorn back.main:app --host 0.0.0.0 --port $PORT`, `/healthz` 헬스체크, **`APP_ENV=production`→쿠키 Secure 자동**.
  이 PC의 psycopg DLL 차단은 **로컬 한정** — Render(리눅스)에선 `psycopg[binary]` 정상 동작(코드 폴백 불필요).
- **Supabase 이식**: `DB/schema.sql` → `DB/policies_supabase.sql`(RLS) 순서로 적용·검증.
  - read-only MCP(`list_tables`·`get_advisors`)로 독립 검증: **3종 테이블 `rls_enabled=true`**
    (`members` 44행 / `groupings` 1행 / `grouping_assignments` 44행).
- **공개 URL E2E 통과**: 로그인 → 업로드(병합 44명) → **Supabase Postgres 저장** → 6개 조 균형 편성 → 저장.

## 주요 결정·변경 (M6에서 추가/수정된 코드)
> 배포 디버깅은 전부 **Render 환경변수 / Supabase 설정** 조정이었고, 아래 3개 외 **앱 로직 코드 변경 없음**.
- **`render.yaml` 신규**: Render Blueprint. 시크릿은 **`sync:false`**(레포·로그에 값 미저장, 대시보드에서 사장님 입력). `APP_ENV=production` 고정.
- **`back/db.py` `make_engine`**: Postgres 접속 시 기본 `connect_args={"prepare_threshold": None}` —
  Supabase **PgBouncer(트랜잭션 풀러) prepared statement 충돌 방지**. SQLite/비-Postgres·호출자 지정 시엔 미적용.
- **`.gitignore`**: 로컬 SQLite(`*.db`/`dev.db`) 제외 추가 — 업로드 개인정보(44명) 커밋 차단.

## 배포 중 해결한 이슈 (재발 방지 — 운영 메모)
1. **`DATABASE_URL` 접두사는 반드시 `postgresql+psycopg://`**. `postgresql://` 로 두면 SQLAlchemy가
   psycopg2(미설치)를 찾아 **첫 DB 쓰기에서 500**. 로그인은 DB를 안 써 멀쩡하므로 혼동 주의(증상이 "로그인은 되는데 업로드/편성만 실패").
2. **연결은 Supabase Session pooler**(`...pooler.supabase.com`, **5432, IPv4**). Render 무료는 Direct connection(**IPv6**)에 **못 붙음**.
   사용자명은 `postgres.<project-ref>` 형식(`postgres.kixbcsanyjvadgvcjqbu`).
3. **DB 비밀번호에 특수문자가 있으면** URL 파싱에서 깨져 `password authentication failed` →
   **영숫자로 재설정**해 해결(또는 URL-encode).

## 공개 인터페이스 / 운영 설정 (다음 세션이 알아야 할 것)
- **Render env**(대시보드, sync:false 4개): `DATABASE_URL`(Supabase Session pooler, `postgresql+psycopg://`),
  `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_JWT_SECRET`. `APP_ENV=production`·`PYTHON_VERSION`은 `render.yaml` 고정.
- **DB 정본은 `DB/schema.sql`**. 배포에선 `DATABASE_URL`이 Postgres라 lifespan의 sqlite 자동생성(`init_schema`)은 **건너뜀** → 스키마 변경 시 `schema.sql` 재적용.
- **접근통제 2중**: 앱레벨 `owner_id` 필터(전 라우트, 1차) + Supabase RLS(`auth.uid()`, 2중 방어). 단, 서버는
  `DATABASE_URL`(권한 롤)로 **직접 접속**하므로 서버 쿼리엔 `auth.uid()` RLS가 적용되지 않음 → **1차 통제는 앱레벨 필터**(§2.7).
- 인증: Supabase Auth 위임, **HS256 legacy JWT Secret** 전제(이메일 확인 OFF). 쿠키 httpOnly+SameSite=Lax+**Secure(production)**.

## 테스트 / 검증 결과
- 로컬 `pytest -q` → **77 passed, 2 skipped**(M6 코드 변경 후 동일).
- 공개 URL 수동 E2E: 로그인→업로드(44명)→Supabase 저장→6조 편성→저장 **통과**.
- Supabase 독립 검증(read-only MCP): 3종 테이블 `rls_enabled=true`, 데이터 44/1/44행.
- 보안 advisor(security) **WARN 3건**(아래 §미해결).

## 미해결 / 주의 / 출시 전 하드닝(§1.7-B / CHECKLIST §F)
- [ ] **Supabase 보안 advisor WARN 3건** 처리(실사용 공개 전):
  - (a) **Leaked Password Protection OFF** — **MVP 의도**(§1.7-B). 실사용 전 ON(HIBP).
  - (b) **`public.rls_auto_enable()` SECURITY DEFINER** 가 `anon`/`authenticated` 로 실행 가능(우리 코드 아님, 기존 프로젝트 함수).
        실사용 전 `EXECUTE` 권한 회수 또는 `SECURITY INVOKER` 전환/노출 스키마 밖으로 이동 검토.
  - (c) 우리 3개 테이블 RLS는 정상(`rls_enabled=true`).
- [ ] **이메일 확인 ON + 커스텀 SMTP**, **CAPTCHA + rate limit**, **백업·로그/모니터링·PII 보관·파기 정책**.
- [ ] **Supabase Auth → URL Configuration의 Site URL**을 Render URL로(이메일 리다이렉트용; 현재 쿠키 기반 플로우엔 필수 아님).
- [ ] **JWT 하드닝**: 현재 HS256(대칭·MVP). 실사용 전 **ES256/비대칭 + JWKS 검증** 재검토(§1.7-B, M4 핸드오프).
- [ ] **CSRF**: SameSite=Lax 1차 방어만 — 상태변경 POST 폼 토큰은 하드닝.
- [ ] **무료 티어 한계**(Render 콜드 스타트, Supabase 한도) 인지 — 실사용 시 유료 이전 기준 마련.
- 참고: `.env`는 사장님 로컬에만 존재(커밋 안 됨). Render는 대시보드 env 사용. **시크릿 노출 이력 시 즉시 재발급**.
