"""M4 인증 테스트.

라이브 Supabase 없이 **순수 단위 검증**을 항상 실행한다:
- HS256 JWT 민팅 → 유효/만료/서명오류/alg=none/aud 검증
- 쿠키 set/clear 플래그(HttpOnly·SameSite=Lax)
- 보호 라우트 /whoami 접근(유효 쿠키) / 차단(무·만료·위조 쿠키 → 401)
- 리다이렉트 의존성(미인증 → 303 /login)
- 비밀번호 정책(길이·복잡도)

추가로 SUPABASE_URL/SUPABASE_ANON_KEY 가 설정돼 있으면 실제 signup/login
라이브 플로우를 돈다(없으면 skip — M3 방식).
"""
from __future__ import annotations

import time

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from back import auth
from back.auth import (
    ACCESS_COOKIE,
    REFRESH_COOKIE,
    AuthError,
    PasswordPolicyError,
    decode_access_token,
    encode_hs256,
    validate_password,
)

TEST_SECRET = "test-hs256-secret-0123456789"
TEST_SUB = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


def _claims(**over) -> dict:
    base = {
        "sub": TEST_SUB,
        "aud": "authenticated",
        "role": "authenticated",
        "email": "user@example.com",
        "exp": int(time.time()) + 3600,
        "iat": int(time.time()),
    }
    base.update(over)
    return base


@pytest.fixture()
def secret_env(monkeypatch):
    monkeypatch.setenv("SUPABASE_JWT_SECRET", TEST_SECRET)
    monkeypatch.setenv("APP_ENV", "local")
    return TEST_SECRET


# ---------------------------------------------------------------------------
# JWT HS256 검증 (순수 파이썬)
# ---------------------------------------------------------------------------
def test_decode_valid_token(secret_env):
    token = encode_hs256(_claims(), TEST_SECRET)
    claims = decode_access_token(token)
    assert claims["sub"] == TEST_SUB
    assert claims["aud"] == "authenticated"


def test_decode_expired_token(secret_env):
    token = encode_hs256(_claims(exp=int(time.time()) - 10), TEST_SECRET)
    with pytest.raises(AuthError):
        decode_access_token(token)
    # leeway 로는 통과 가능
    assert decode_access_token(token, leeway=60)["sub"] == TEST_SUB


def test_decode_bad_signature(secret_env):
    token = encode_hs256(_claims(), "WRONG-secret")
    with pytest.raises(AuthError):
        decode_access_token(token)  # 서버 시크릿과 불일치


def test_decode_tampered_payload(secret_env):
    token = encode_hs256(_claims(), TEST_SECRET)
    head, payload, sig = token.split(".")
    other = auth._b64url_encode(b'{"sub":"evil","aud":"authenticated"}')
    with pytest.raises(AuthError):
        decode_access_token(f"{head}.{other}.{sig}")


def test_decode_rejects_alg_none(secret_env):
    # alg=none 서명우회 토큰은 거부돼야 한다.
    import json
    h = auth._b64url_encode(json.dumps({"alg": "none", "typ": "JWT"}).encode())
    p = auth._b64url_encode(json.dumps(_claims()).encode())
    with pytest.raises(AuthError):
        decode_access_token(f"{h}.{p}.")


def test_decode_malformed(secret_env):
    for bad in ["", "abc", "a.b", "a.b.c.d"]:
        with pytest.raises(AuthError):
            decode_access_token(bad)


def test_decode_bad_audience(secret_env):
    token = encode_hs256(_claims(aud="other"), TEST_SECRET)
    with pytest.raises(AuthError):
        decode_access_token(token)  # 기본 audience="authenticated"
    # audience 검사를 끄면 통과
    assert decode_access_token(token, audience=None)["sub"] == TEST_SUB


def test_decode_uses_env_secret(secret_env):
    token = encode_hs256(_claims(), TEST_SECRET)
    # secret 인자 없이 → 환경변수 SUPABASE_JWT_SECRET 사용
    assert decode_access_token(token)["sub"] == TEST_SUB


# ---------------------------------------------------------------------------
# 비밀번호 정책
# ---------------------------------------------------------------------------
def test_password_policy():
    validate_password("abcd1234")          # 8자 + 영문 + 숫자 → OK
    with pytest.raises(PasswordPolicyError):
        validate_password("ab12")          # 너무 짧음
    with pytest.raises(PasswordPolicyError):
        validate_password("abcdefgh")      # 숫자 없음
    with pytest.raises(PasswordPolicyError):
        validate_password("12345678")      # 영문 없음


# ---------------------------------------------------------------------------
# 쿠키 set / clear  (Starlette Response 를 직접 검사 — 네트워크/쿠키잼 영향 없음)
# ---------------------------------------------------------------------------
def _set_cookie_lines(response) -> list[str]:
    """Response.raw_headers 에서 Set-Cookie 라인(문자열) 목록을 추출."""
    return [v.decode("latin-1") for (k, v) in response.raw_headers if k == b"set-cookie"]


def test_set_cookies_flags(secret_env):
    from fastapi import Response

    resp = Response()
    auth.set_auth_cookies(resp, "ACCESS.T.OKEN", "REFRESH.T.OKEN")
    lines = _set_cookie_lines(resp)
    joined = " | ".join(lines)
    assert ACCESS_COOKIE in joined and REFRESH_COOKIE in joined
    # httpOnly + SameSite=Lax 플래그 확인(로컬이라 Secure 는 없음)
    access_line = next(h for h in lines if h.startswith(ACCESS_COOKIE))
    assert "httponly" in access_line.lower()
    assert "samesite=lax" in access_line.lower()
    assert "secure" not in access_line.lower()  # APP_ENV=local


def test_set_cookies_secure_in_production(monkeypatch):
    from fastapi import Response

    monkeypatch.setenv("APP_ENV", "production")
    resp = Response()
    auth.set_auth_cookies(resp, "ACCESS.T.OKEN", "REFRESH.T.OKEN")
    access_line = next(h for h in _set_cookie_lines(resp) if h.startswith(ACCESS_COOKIE))
    assert "Secure" in access_line  # 배포 시 Secure 분기


def test_clear_cookies(secret_env):
    from fastapi import Response

    resp = Response()
    auth.clear_auth_cookies(resp)
    lines = _set_cookie_lines(resp)
    joined = " | ".join(lines)
    assert ACCESS_COOKIE in joined and REFRESH_COOKIE in joined
    # 삭제는 Max-Age=0(또는 과거 expires)로 표현된다.
    low = joined.lower()
    assert "max-age=0" in low or 'max-age=""' in low or "expires=" in low


# ---------------------------------------------------------------------------
# 보호 라우트 /whoami — 접근 / 차단
# ---------------------------------------------------------------------------
@pytest.fixture()
def client(secret_env):
    # auth.router 를 포함한 최소 앱(main.py 와 동일 구성)
    app = FastAPI()
    app.include_router(auth.router)
    auth.register_auth_handlers(app)
    return TestClient(app)


def test_whoami_with_valid_cookie(client):
    token = encode_hs256(_claims(), TEST_SECRET)
    r = client.get("/whoami", cookies={ACCESS_COOKIE: token})
    assert r.status_code == 200
    assert r.json()["owner_id"] == TEST_SUB


def test_whoami_without_cookie_401(client):
    r = client.get("/whoami")
    assert r.status_code == 401


def test_whoami_expired_cookie_401(client):
    token = encode_hs256(_claims(exp=int(time.time()) - 10), TEST_SECRET)
    r = client.get("/whoami", cookies={ACCESS_COOKIE: token})
    assert r.status_code == 401


def test_whoami_forged_cookie_401(client):
    token = encode_hs256(_claims(), "attacker-secret")
    r = client.get("/whoami", cookies={ACCESS_COOKIE: token})
    assert r.status_code == 401


def test_logout_clears_cookie(client):
    r = client.post("/logout")
    assert r.status_code == 200
    joined = " | ".join(r.headers.get_list("set-cookie"))
    assert ACCESS_COOKIE in joined


# ---------------------------------------------------------------------------
# 리다이렉트 의존성(페이지용): 미인증 → 303 /login
# ---------------------------------------------------------------------------
def test_redirect_dependency(secret_env):
    app = FastAPI()
    auth.register_auth_handlers(app)

    @app.get("/page")
    def _page(owner_id: str = Depends(auth.get_current_user_or_redirect)):
        return {"owner_id": owner_id}

    client = TestClient(app)
    # 미인증 → 로그인으로 리다이렉트
    r = client.get("/page", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login"
    # 유효 쿠키 → 통과
    token = encode_hs256(_claims(), TEST_SECRET)
    r2 = client.get("/page", cookies={ACCESS_COOKIE: token}, follow_redirects=False)
    assert r2.status_code == 200
    assert r2.json()["owner_id"] == TEST_SUB


def test_optional_user(secret_env):
    app = FastAPI()

    @app.get("/opt")
    def _opt(owner=Depends(auth.get_optional_user)):
        return {"owner": owner}

    client = TestClient(app)
    assert client.get("/opt").json()["owner"] is None
    token = encode_hs256(_claims(), TEST_SECRET)
    assert client.get("/opt", cookies={ACCESS_COOKIE: token}).json()["owner"] == TEST_SUB


# ---------------------------------------------------------------------------
# config 누락 처리
# ---------------------------------------------------------------------------
def test_signup_requires_config(monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_ANON_KEY", raising=False)
    # 비밀번호 정책은 통과하되, URL/anon 키 없으면 SupabaseConfigError
    with pytest.raises(auth.SupabaseConfigError):
        auth.signup("user@example.com", "abcd1234")


def test_decode_requires_secret(monkeypatch):
    monkeypatch.delenv("SUPABASE_JWT_SECRET", raising=False)
    token = encode_hs256(_claims(), TEST_SECRET)
    with pytest.raises(auth.SupabaseConfigError):
        decode_access_token(token)  # 시크릿 미설정


# ---------------------------------------------------------------------------
# 라이브 Supabase 플로우 (SUPABASE_URL/ANON_KEY 있을 때만)
# ---------------------------------------------------------------------------
@pytest.mark.skipif(
    not auth.supabase_configured(),
    reason="SUPABASE_URL/SUPABASE_ANON_KEY 미설정 — 라이브 Supabase 플로우 skip",
)
def test_live_signup_login_flow():
    import uuid

    email = f"m4test+{uuid.uuid4().hex[:12]}@example.com"
    password = "Aiffel-test-1234"
    # 가입(이메일 확인 OFF 전제) → 로그인 → JWT 검증
    try:
        auth.signup(email, password)
    except auth.AuthError:
        # 이미 존재하거나 가입 제한이면 바로 로그인 시도
        pass
    data = auth.login(email, password)
    assert data.get("access_token")
    claims = decode_access_token(data["access_token"])
    assert claims.get("sub")
