# M5 웹 통합 + 템플릿 핸드오프

- 날짜 / 세션: 2026-12-18 / M5 (선행: M1·M2·M3·M4)

## 완료한 것
- M1(파싱)·M2(엔진)·M3(DB)·M4(인증)을 **라우트 + Jinja2 화면**으로 결합 → 로컬에서 도는 앱 완성.
- **라우트 재구성**(`back/main.py`): 브라우저용 **HTML 폼 플로우가 주(主)**. M4 의 JSON API 라우터는
  경로 충돌을 피해 **`/api/*`** 로 포함(`auth.router`, `prefix="/api"`) — 같은 경로 중복 등록 없음.
  `auth.register_auth_handlers(app)`(AuthRedirect→303 /login) 유지, `auth.*` 헬퍼 전량 재사용.
- `front/templates` 8종 + `front/static/style.css`(최소·한국어 UI). 결과 화면에 **조별 통계**(인원·성비·평균 출석률·평균 나이) 표시.
- **로컬 데모 SQLite 폴백**: `lifespan` 에서 `DATABASE_URL` 이 `sqlite*` 면 기동 시 `init_schema()` 자동 실행.
- **`back/tests/test_web.py`**(FastAPI TestClient, 라이브 의존 없음): **17개 전부 통과**.
  전체 `pytest -q` → **77 passed, 2 skipped**(M1 16 + M2 16 + M3 7 + M4 21 + **M5 17** = 77; skip 2 = 라이브 Postgres·라이브 Supabase).

## 주요 결정·변경 (PRD/TECH_SPEC와 달라진 점)
- **M4 JSON 라우트를 `/api/*` 로 이동**(TECH_SPEC §2.9 초안은 `/login`·`/signup` 단일): 폼 플로우(`/login`,`/signup`,`/logout`)와
  충돌 방지. JSON API(`/api/login`,`/api/signup`,`/api/logout`,`/api/whoami`)는 그대로 유지(프로그램/테스트용). M4 `back/auth.py` 는 **무변경**.
- **FastAPI `lifespan`** 사용(`on_event` deprecated 회피). sqlite 가 아니거나 `DATABASE_URL` 미설정이면 조용히 패스(앱은 뜬다).
- **업로드 검증 선제 차단**: 두 파일 필수·용량 상한 `MAX_UPLOAD_MB=5`·빈 파일 거부 → 그 다음 `parse_and_merge`.
  파싱 예외(ParsingError 4종)는 **저장 전** 잡아 FR-5 안내로 변환(멤버 미저장).
- **조 개수 입력**은 `Form(str)` 로 받아 직접 int 파싱 → 공백/비정수도 **422 대신** 폼 안내(G-3). 0·음수·인원초과는 엔진 `ValueError` 를 잡아 안내.
- **GET `/grouping/{id}` 통계 재구성**: 저장 테이블엔 stats 를 두지 않으므로 `list_assignments`+`list_members`
  로 조별 레코드를 모아 M2 와 **동일 산출식**(`main._group_stats`)으로 통계 계산. 잘못된 UUID/타 소유자/없음 → **404**.
- 로그인/가입 **실패는 일반 메시지**(계정 존재 여부 비노출). 단, 비밀번호 **정책 안내**는 노출(도움말, 열거 위험 없음).
  `seed` 미지정(매 실행 새 초안) — 재현 필요 시 `assign_groups(..., seed=)` 로 확장 가능.

## 추가·수정된 파일 & 공개 인터페이스 (라우트)
### 파일
- **수정**: `back/main.py`(웹 라우트 전량 + lifespan + /api 재배치).
- **신규**: `front/templates/{base,index,login,signup,upload,members,grouping,result}.html`,
  `front/static/style.css`, `back/tests/test_web.py`.
- (M4) `back/auth.py` 무변경. (M1·M2·M3) 무변경.

### 라우트 (front/templates 렌더, 모두 한국어)
| 메서드 | 경로 | 설명 | 인증 |
|---|---|---|---|
| GET | `/` | 랜딩/대시보드(`get_optional_user` 분기) | - |
| GET | `/healthz` | 헬스체크 200 | - |
| GET/POST | `/login` | 로그인 폼 / 제출(성공 303 `/`, 실패 폼 재렌더) | - |
| GET/POST | `/signup` | 가입 폼 / 제출(이메일확인 OFF 면 자동 로그인) | - |
| POST | `/logout` | 쿠키 삭제 후 303 `/` | - |
| GET/POST | `/upload` | 업로드 폼 / 2파일→`parse_and_merge`→`upsert_members`(303 `/members`) | ✅ redirect |
| GET | `/members` | `list_members` 표(이름·성별·나이·출석률·기존조) | ✅ |
| GET/POST | `/grouping` | 조개수 폼 / 실행→`assign_groups`(P 반영)→`save_grouping`→결과 렌더 | ✅ |
| GET | `/grouping/{id}` | 저장된 편성 + 조별 통계(타 소유자/없음/잘못된 id → 404) | ✅ |
| (M4) * | `/api/{signup,login,logout,whoami}` | JSON API(변경 없음, 경로만 `/api/*`) | whoami ✅ |

- 보호 데이터 라우트는 모두 `owner_id = Depends(auth.get_current_user_or_redirect)` + `db = Depends(get_db)`.
- 템플릿 헬퍼 `main.render(request, name, *, status_code, user, **ctx)` — 공통 `user` 주입.

## 테스트 방법과 결과
- 실행(루트): `.\.venv\Scripts\python.exe -m pytest -q` → **77 passed, 2 skipped** ✅
- `test_web.py` 커버리지(라이브 의존 없음, 인증·DB 의존성 override):
  - **FR-2/G-2**: 미인증 `/members`·`/upload`·`/grouping`·`/grouping/{id}`·POST `/grouping` → 303 `/login`(auth override 안 함). 공개 폼 200. 빈 로그인 입력 → 400 안내.
  - **FR-3/4**: 더미 2파일 업로드 → 303 → `/members` 에 "총 44명"·실제 이름 표시, DB 저장 44건.
  - **FR-5/G-3**: 필수컬럼 누락 파일 → 400 "처리할 수 없습니다"(멤버 0 저장), 파일 미지정 → 400, 잘못된 k(`abc`/빈칸/0/-3/999) → 400 폼 안내(저장 0), 명단 없이 편성 → 400 "명단을 업로드".
  - **FR-6/7/8**: `/grouping` 6조 실행 → 200, "1조"~"6조"·"평균 출석률"·"총 44명" 렌더, `groupings` 1건 저장(num_groups=6). `/grouping/{id}` 재조회 200.
  - **FR-9**: 1회 실행 후 `build_prev_pairs_from_db` 비어있지 않음(재실행이 P 반영) → 재실행 시 `groupings` 2건.
  - **FR-10/G-4**: A 가 만든 `/grouping/{id}` 를 B 로 조회 → 404, B 의 `/members` "총 0명". 잘못된 UUID → 404.
- **라이브 E2E 수동 확인**(override 없이 실제 코드 경로): `DATABASE_URL=sqlite:///./dev.db` + 테스트 JWT 쿠키로
  업로드→명단(총 44명)→편성(결과·통계)→로그아웃까지 통과. lifespan 의 `init_schema` 동작 확인.

## 로컬 실행법 (이 PC = SQLite 폴백)
> 이 PC 는 psycopg(실 Postgres) 드라이버 **DLL 차단**으로 로컬 Postgres 미동작(M3 핸드오프). **로컬 데모는 SQLite**.
> SQLAlchemy 순수파이썬 폴백(M3 가 적용한 `.pyd`→`.pyd.blocked` 8개)이 유지돼야 `back.main` import·uvicorn 기동 가능.

```powershell
# (venv 활성 상태, 루트에서)
$env:DATABASE_URL = "sqlite:///./dev.db"   # sqlite 면 기동 시 테이블 자동 생성(init_schema)
$env:APP_ENV = "local"
uvicorn back.main:app --reload
# http://127.0.0.1:8000  — 가입/로그인은 아래 Supabase .env 필요(미설정 시 로그인 폼이 '인증 서버 미설정' 안내)
```
- **인증 없이도** 뜨는 화면: `/`, `/healthz`, `/login`·`/signup` 폼(제출만 Supabase 필요).
- 업로드/명단/편성 등 데이터 화면은 **로그인 쿠키 필요**(라이브 Supabase 또는 동일 시크릿으로 발급된 HS256 토큰).

## 라이브 로그인에 필요한 Supabase `.env` (★ 사용자 작업 — 커밋 금지)
> `.env` 는 이 세션에서 **만들지 않았다**(규칙: `.env.example` 만 커밋). 아래를 루트 `.env` 에 채우면 폼 가입·로그인이 실제 동작.
```
DATABASE_URL=sqlite:///./dev.db          # 로컬 데모(이 PC). 실 Postgres/Supabase 는 M6
SUPABASE_URL=https://<project-ref>.supabase.co
SUPABASE_ANON_KEY=<anon public key>      # 공개(anon) 키만. service_role 금지
SUPABASE_JWT_SECRET=<HS256 JWT Secret>   # Project Settings→API→JWT(legacy HS256). 본 구현 전제
APP_ENV=local                            # production 이면 쿠키 Secure 자동
```
- Supabase Authentication: **이메일 확인(Confirm email) OFF**(MVP), 비밀번호 정책 최소 8자(앱과 일치).
- 신규 프로젝트가 비대칭(ES256/RS256) 기본이면 **HS256 JWT Secret** 사용으로 맞출 것(아니면 M6 에서 JWKS 검증 확장). (M4 핸드오프 참조)

## 다음 모듈이 알아야 할 것 — M6(배포·이식)
- `git init`·커밋(.env 제외) → GitHub push → **Render Web Service**(Build `pip install -r requirements.txt`,
  Start `uvicorn back.main:app --host 0.0.0.0 --port $PORT`) → **Supabase 에 `DB/schema.sql` → `DB/policies_supabase.sql`(RLS)** 적용 →
  Render env `DATABASE_URL`=Supabase·`APP_ENV=production`(쿠키 Secure 자동).
- 배포 시 `DATABASE_URL` 이 Postgres 가 되면 lifespan 의 sqlite 자동생성은 **건너뜀** → 스키마는 `schema.sql` 로 관리(정본).
- 앱 레벨 owner 필터는 이미 전 라우트 적용. **RLS 는 M6 에서 2중 방어로 추가**(실사용 공개 전 필수).

## 미해결 / 주의 / TODO
- [ ] **라이브 Supabase 검증 대기**: 폼 가입/로그인은 위 `.env` 설정 후 실제 왕복 가능(현재는 미설정 시 '인증 서버 미설정' 안내).
- [ ] **CSRF**: SameSite=Lax 1차 방어만(상태변경 POST 폼 토큰은 하드닝 — TECH_SPEC §2.8, CHECKLIST §F).
- [ ] **venv `.pyd` 폴백 유지 필요**(M3/M4 와 동일): `pip` 재설치 시 SQLAlchemy 순수파이썬 폴백 재적용해야 import 가능.
- [ ] **커밋은 M6 에서**. M5 는 커밋하지 않음. `.env` 는 만들지 않음(`.env.example` 만).
- [ ] 결과 화면 가중치 UI/프리셋은 스코프 밖(기본 가중치 1.0 유지, M2 TODO).
