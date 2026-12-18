# M4 인증 핸드오프

- 날짜 / 세션: 2026-12-18 / M4 (선행: M0; 병렬 M1·M2·M3)

## 완료한 것
- **`back/auth.py`**: Supabase Auth 위임 + httpOnly 쿠키 + **순수 파이썬 HS256 JWT 검증** 의존성.
  - 회원가입/로그인(httpx + anon 키), 쿠키 set/clear, `get_current_user`(→`owner_id`), 리다이렉트/옵셔널 변형.
  - JSON API 라우터(`/signup`·`/login`·`/logout`) + **임시 보호 라우트 `/whoami`**.
- **`back/main.py`**: `app.include_router(auth.router)` + `auth.register_auth_handlers(app)` 연결.
- **`back/tests/test_auth.py`**: 라이브 Supabase 없이 도는 단위 테스트(JWT 유효/만료/위조/alg=none/aud, 쿠키 플래그, 보호 라우트 접근/차단, 리다이렉트, 비밀번호 정책) + 라이브 signup/login(env 있을 때만).
- **테스트 결과**: 루트에서 `.\.venv\Scripts\python.exe -m pytest -q` → **60 passed, 2 skipped**
  (M1 16 + M2 16 + M3 7 + **M4 21** = 60; skip 2 = 라이브 Postgres(M3) + 라이브 Supabase(M4)).

## 주요 결정 (TECH_SPEC와 달라지거나 보강한 점)
- **JWT 검증을 순수 파이썬(`hmac`/`hashlib`)으로 직접 구현** (`decode_access_token`). 이 PC의 앱제어 정책이
  컴파일 `cryptography` 백엔드를 차단할 수 있어(공유노트 `ENV_sqlalchemy_psycopg_dll_block.md`),
  서명 검증이 어떤 컴파일 확장에도 의존하지 않게 했다. python-jose/cryptography는 **import는 되지만 사용하지 않음**.
  - `alg != "HS256"` 는 거부 → **alg=none 서명우회 공격 차단**. 서명비교는 `hmac.compare_digest`(상수시간).
  - `exp`/`nbf`(leeway 지원), `aud`(기본 `"authenticated"`, 토큰에 있으면 일치 요구) 검사.
- **M4는 JSON API 라우트**(`/signup`,`/login`,`/logout`,`/whoami`)로 독립 테스트 가능하게 함.
  TECH_SPEC §2.9의 **HTML 폼 페이지(GET /login, /signup)는 M5**가 추가하며, 같은 `auth.*` 함수를 재사용한다.
- **로그인/가입 입력은 JSON(pydantic `Credentials{email,password}`)**. M5는 폼(`application/x-www-form-urlencoded`)
  핸들러를 추가하되 내부는 `auth.signup/login/set_auth_cookies` 재사용(아래 "M5 연결" 참고).
- 이메일 검증은 가벼운 형식 체크(`@`·도메인 `.`)로만 — `email-validator` 의존성 추가 안 함.

## 공개 인터페이스 (`back.auth`)

### 상수
- `ACCESS_COOKIE = "sb_access"` (access_token, JWT) · `REFRESH_COOKIE = "sb_refresh"` (refresh_token)
- `DEFAULT_AUDIENCE = "authenticated"` · `PASSWORD_MIN_LENGTH = 8`
- 쿠키 수명: access 3600s, refresh 30일. 옵션: `httponly=True`, `samesite="lax"`, `path="/"`,
  `secure=(APP_ENV=="production")`.

### 예외
- `AuthError`(기반) · `PasswordPolicyError` · `InvalidCredentials` · `SupabaseConfigError` · `AuthRedirect(location)`.

### 함수
- `validate_password(password) -> None` — 최소 8자 + 영문 + 숫자. 위반 시 `PasswordPolicyError`(비번값 미노출).
- `signup(email, password) -> dict` — `POST {SUPABASE_URL}/auth/v1/signup` (anon). 이메일확인 OFF면 세션 포함 가능.
- `login(email, password) -> dict` — `POST /auth/v1/token?grant_type=password`. 반환 `{access_token, refresh_token, user, ...}`.
  자격증명 오류 → `InvalidCredentials`(일반 메시지).
- `set_auth_cookies(response, access_token, refresh_token)` / `clear_auth_cookies(response)` — Starlette `Response`에 적용.
- `decode_access_token(token, *, secret=None, audience="authenticated", verify_exp=True, leeway=0) -> dict`
  — 서명 검증 후 클레임 반환. `secret` 생략 시 `SUPABASE_JWT_SECRET` 사용.
- `encode_hs256(payload, secret) -> str` — **테스트/내부용** 토큰 생성(운영 토큰은 Supabase 발급).
- `supabase_configured() -> bool` — `SUPABASE_URL`+`SUPABASE_ANON_KEY` 존재(라이브 테스트 skip 판정).

### ★ 의존성 (M5가 쓸 것)
- **`get_current_user(request) -> str`** — 쿠키 JWT 검증 → **`owner_id`(= Supabase user UUID 문자열)**. 실패 시 **HTTP 401**.
  - 사용: `def route(owner_id: str = Depends(auth.get_current_user)): ...` → 그대로 M3 `list_members(db, owner_id, ...)` 등에 전달.
- `get_current_user_or_redirect(request) -> str` — **페이지용**. 미인증 시 **303 `/login`**(`AuthRedirect`→핸들러).
- `get_optional_user(request) -> str|None` — 랜딩/분기용(예외 없음).
- `register_auth_handlers(app)` — `AuthRedirect`→303 핸들러 등록(main에서 1회 호출, 이미 적용됨).

### 라우터 (`auth.router`, main에 include됨)
| 메서드 | 경로 | 설명 | 인증 |
|---|---|---|---|
| POST | `/signup` | `Credentials` → 가입, 세션오면 쿠키설정 | - |
| POST | `/login` | `Credentials` → 로그인·쿠키설정 | - |
| POST | `/logout` | 쿠키 삭제(항상 200) | - |
| GET | `/whoami` | `{owner_id}` 반환 | ✅(401) |

## M5 연결 (표준 사용 패턴)
```python
from fastapi import Depends
from back import auth
from back.db import get_db, list_members, members_to_records, upsert_members, \
    save_grouping, build_prev_pairs_from_db

@app.get("/members")
def members(owner_id: str = Depends(auth.get_current_user),  # 미인증 → 401
            db=Depends(get_db)):
    return list_members(db, owner_id)        # owner_id 로 소유자 범위 강제(M3)

# 페이지(HTML)면 리다이렉트 의존성:
@app.get("/upload")  # GET 폼 페이지
def upload_page(owner_id: str = Depends(auth.get_current_user_or_redirect)):
    ...  # 미인증 시 303 /login

# 폼 로그인(HTML form POST) 예:
@app.post("/login")  # M5의 폼 핸들러 — JSON 대신 Form(...) 받고 내부는 재사용
def login_form(response, email: str = Form(...), password: str = Form(...)):
    data = auth.login(email, password)                 # InvalidCredentials 잡아 폼에 안내
    auth.set_auth_cookies(response, data["access_token"], data.get("refresh_token"))
    return RedirectResponse("/", 303)
```
- **owner_id 는 문자열 UUID** 그대로 M3 리포지토리에 넘기면 됨(M3가 내부에서 `uuid.UUID` 변환).
- M5가 추가할 것: `front/templates`의 `login.html`·`signup.html`(GET), 폼 POST 핸들러(위처럼 `auth.*` 재사용),
  보호 데이터 라우트(`/members`,`/upload`,`/grouping`,`/grouping/{id}`)에 `get_current_user[_or_redirect]` 의존성.
- 로그인 실패 메시지는 **계정 존재여부 노출 금지**(이미 일반화됨, CHECKLIST G-2).

## ★ Supabase 설정 — 사용자가 할 일 (라이브 전 필수)
현재 세션의 **Supabase MCP에 프로젝트가 이미 연결**돼 있다.
- 프로젝트 API URL: `https://kixbcsanyjvadgvcjqbu.supabase.co` (= `SUPABASE_URL`).
- **anon(공개) 키는 MCP `get_publishable_keys` 로 조회 가능**(값은 공개 키지만 커밋 문서엔 미기재 — 조회해서 `.env`에).
  - 조회된 anon 키가 **legacy JWT(헤더 `alg:HS256`)** 였다 → 이 프로젝트는 **HS256 서명**을 쓰는 것으로 보이며,
    본 구현의 순수파이썬 HS256 검증과 **호환**될 가능성이 높다(아래 JWT Secret로 최종 확인).
- 그러나 **`SUPABASE_JWT_SECRET`(서버 시크릿)·Auth 설정**은 MCP로 노출/변경되지 않아 **사용자 결정/입력**이 필요하다.
  **`.env`는 이 세션에서 만들지 않았다**(규칙: `.env.example`만, 커밋 금지). 라이브 테스트는 아래 전까지 **skip**(코드는 준비 완료).

1. **Supabase 프로젝트 생성**(또는 기존 프로젝트 사용).
2. **Authentication 설정**:
   - **이메일 확인(Confirm email) OFF** (MVP 전제). *출시 전엔 ON + SMTP — CHECKLIST §F.*
   - **비밀번호 정책**을 앱과 **일치**(최소 8자 등)하게 설정.
3. **`.env` 채우기**(`.env.example` 참고, **커밋 금지**):
   - `SUPABASE_URL=https://<project-ref>.supabase.co`
   - `SUPABASE_ANON_KEY=<anon public key>`  ← 공개(anon) 키만. **service_role 금지**.
   - `SUPABASE_JWT_SECRET=<Project Settings → API → JWT Settings 의 JWT Secret>`  ← **HS256 대칭 시크릿**.
     - ⚠️ Supabase 신규 프로젝트는 비대칭(ES256/RS256) 키가 기본일 수 있음. 본 구현은 **HS256**을 전제(TECH_SPEC §2.8).
       JWT Settings에서 **HS256(legacy) JWT Secret**을 사용/확인할 것. (비대칭이면 M6에서 JWKS 검증으로 확장 필요)
   - (배포) `APP_ENV=production` 이면 쿠키 `Secure` 자동.
4. 설정 후 라이브 검증: `.\.venv\Scripts\python.exe -m pytest -q` → `test_live_signup_login_flow` 실행됨.

## 테스트 방법과 결과
- 실행(루트): `.\.venv\Scripts\python.exe -m pytest -q` → **60 passed, 2 skipped** ✅
- **JWT**: 유효 토큰 통과 / **만료**(exp 과거)·**위조서명**·**페이로드 변조**·**alg=none**·**형식오류**·**aud 불일치** 모두 거부.
  시크릿은 env(`SUPABASE_JWT_SECRET`)에서 로드.
- **쿠키**: `set_auth_cookies` → `HttpOnly`·`SameSite=lax`(로컬 Secure 없음), `APP_ENV=production` → `Secure` 포함.
  `clear_auth_cookies` → `Max-Age=0` 삭제.
- **보호 라우트**: `/whoami` — 유효 쿠키 200(`owner_id` 반환) / 무쿠키·만료·위조 쿠키 **401**. 페이지 의존성은 미인증 **303 `/login`**.
- **비밀번호 정책**: 짧음/숫자없음/영문없음 거부, `abcd1234` 통과.
- **config 누락**: `SUPABASE_URL/ANON` 없으면 `signup`→`SupabaseConfigError`, `SUPABASE_JWT_SECRET` 없으면 `decode_access_token`→`SupabaseConfigError`.
- **라이브**(skip): `test_live_signup_login_flow` 는 `supabase_configured()` 일 때만. 실제 Supabase signup→login→JWT `sub` 확인.

## 미해결 / 주의 / TODO
- [ ] **라이브 Supabase 검증 대기**: 위 "사용자가 할 일" 완료 후 라이브 테스트 통과 확인(현재 skip).
- [ ] **HS256 전제 재확인**: Supabase 프로젝트가 비대칭 JWT면 `decode_access_token`은 거부(alg 불일치).
      HS256 JWT Secret 사용으로 맞추거나, 필요 시 M6에서 JWKS/비대칭 검증 추가.
- [ ] **CSRF**: SameSite=Lax 로 1차 방어. 상태변경 POST에 폼 토큰은 여유 시(TECH_SPEC §2.8 주석) — M5/하드닝.
- [ ] **venv `.pyd` 조치 유지**: M3가 적용한 SQLAlchemy 순수파이썬 폴백이 유지돼야 `back.main` import 가능(이미 적용됨, `pip` 재설치 시 재적용).
- [ ] git 커밋은 **M6**에서. M4는 커밋하지 않음. `.env`는 만들지 않음(`.env.example`만).
- [ ] 비번·토큰 **로그 미기록** 원칙 유지(auth.py 준수) — M5 라우트에서도 동일하게.
