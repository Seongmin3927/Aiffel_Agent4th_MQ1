"""M4 인증 — Supabase Auth 위임 + httpOnly 쿠키 + JWT 검증 의존성.

설계(= docs/2_TECH_SPEC.md §2.8):
- **회원가입/로그인**은 Supabase Auth(GoTrue) REST 를 **httpx + anon 키**로 호출한다.
- 로그인 성공 시 받은 `access_token`(JWT)·`refresh_token` 을
  **httpOnly·SameSite=Lax 쿠키**(배포 시 Secure)로 저장한다. 토큰을 클라이언트 JS 에 노출하지 않는다.
- 보호 라우트는 쿠키의 access_token 을 **HS256 + SUPABASE_JWT_SECRET 서명 검증**해
  `sub`(= Supabase user UUID)을 돌려준다. 이 값이 그대로 DB 계층의 `owner_id`.

★ JWT 검증은 **순수 파이썬(`hmac`/`hashlib`)** 으로 직접 구현한다.
  이 PC 의 애플리케이션 제어 정책이 컴파일 `cryptography` 백엔드를 차단할 수 있어
  (공유노트 ENV_sqlalchemy_psycopg_dll_block.md 참조), 서명 검증 경로가
  어떤 컴파일 확장에도 의존하지 않도록 한다. `alg != HS256` 은 거부(alg=none 공격 차단).

보안 원칙(CLAUDE.md):
- service_role 키는 여기서 쓰지 않는다(anon 키 + JWT 시크릿만).
- 비밀번호·토큰 값을 **로그/예외 메시지/URL 에 남기지 않는다**.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from typing import Any, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

# ---------------------------------------------------------------------------
# 쿠키 이름/옵션 (M5 가 그대로 사용)
# ---------------------------------------------------------------------------
ACCESS_COOKIE = "sb_access"    # Supabase access_token (JWT, HS256)
REFRESH_COOKIE = "sb_refresh"  # Supabase refresh_token (세션 갱신용)

# 쿠키 수명(초). access 는 짧게(토큰 자체도 ~1h), refresh 는 길게.
_ACCESS_MAX_AGE = 60 * 60            # 1시간
_REFRESH_MAX_AGE = 60 * 60 * 24 * 30  # 30일

# Supabase access_token 의 기본 audience.
DEFAULT_AUDIENCE = "authenticated"

# 비밀번호 정책(PRD §1.7 A): 최소 길이 + 복잡도.
PASSWORD_MIN_LENGTH = 8


# ---------------------------------------------------------------------------
# 예외
# ---------------------------------------------------------------------------
class AuthError(Exception):
    """인증 관련 일반 오류(서명/만료/형식 등). 메시지에 토큰 값을 넣지 않는다."""


class PasswordPolicyError(AuthError):
    """비밀번호가 정책(최소 길이·복잡도)을 만족하지 않음."""


class InvalidCredentials(AuthError):
    """Supabase 가 자격 증명을 거부(로그인 실패)."""


class SupabaseConfigError(AuthError):
    """SUPABASE_URL/ANON_KEY/JWT_SECRET 환경변수 미설정."""


class AuthRedirect(Exception):
    """페이지 라우트에서 미인증 시 로그인 페이지로 보내기 위한 신호.

    main.register_auth_handlers(app) 가 이 예외를 303 리다이렉트로 변환한다.
    API 라우트는 대신 strict 의존성 get_current_user(→401)를 쓴다.
    """

    def __init__(self, location: str = "/login") -> None:
        self.location = location
        super().__init__(location)


# ---------------------------------------------------------------------------
# 환경변수 (호출 시점에 읽는다 — import 시 강제하지 않음)
# ---------------------------------------------------------------------------
def _env(name: str) -> Optional[str]:
    v = os.environ.get(name)
    return v.strip() if v else None


def _require(name: str) -> str:
    v = _env(name)
    if not v:
        # 값이 아니라 '어떤 변수'가 없는지만 알린다(시크릿 미노출).
        raise SupabaseConfigError(f"환경변수 {name} 가 설정되지 않았습니다.")
    return v


def _supabase_base_url() -> str:
    return _require("SUPABASE_URL").rstrip("/")


def _anon_key() -> str:
    return _require("SUPABASE_ANON_KEY")


def _jwt_secret() -> str:
    return _require("SUPABASE_JWT_SECRET")


def _is_production() -> bool:
    return (os.environ.get("APP_ENV") or "local").strip().lower() == "production"


def supabase_configured() -> bool:
    """signup/login 라이브 호출에 필요한 최소 환경변수가 있는가(테스트 skip 판정용)."""
    return bool(_env("SUPABASE_URL") and _env("SUPABASE_ANON_KEY"))


# ---------------------------------------------------------------------------
# 비밀번호 정책
# ---------------------------------------------------------------------------
def validate_password(password: str) -> None:
    """최소 길이 + 복잡도(영문자 1 + 숫자 1 이상)를 강제. 위반 시 PasswordPolicyError.

    - Supabase 측 정책과 별개로 **앱에서 1차 검증**(PRD §1.7, TECH_SPEC §2.8).
    - 예외 메시지에 비밀번호 값을 절대 포함하지 않는다.
    """
    if not isinstance(password, str) or len(password) < PASSWORD_MIN_LENGTH:
        raise PasswordPolicyError(
            f"비밀번호는 최소 {PASSWORD_MIN_LENGTH}자 이상이어야 합니다."
        )
    has_alpha = any(c.isalpha() for c in password)
    has_digit = any(c.isdigit() for c in password)
    if not (has_alpha and has_digit):
        raise PasswordPolicyError("비밀번호는 영문자와 숫자를 모두 포함해야 합니다.")


def _valid_email(email: str) -> bool:
    if not isinstance(email, str):
        return False
    email = email.strip()
    if "@" not in email or email.startswith("@") or email.endswith("@"):
        return False
    local, _, domain = email.partition("@")
    return bool(local) and "." in domain and not domain.startswith(".")


# ---------------------------------------------------------------------------
# JWT (HS256) — 순수 파이썬 검증
# ---------------------------------------------------------------------------
def _b64url_decode(segment: str) -> bytes:
    pad = -len(segment) % 4
    return base64.urlsafe_b64decode(segment + ("=" * pad))


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def encode_hs256(payload: dict[str, Any], secret: str) -> str:
    """HS256 JWT 생성. **테스트/내부용** (운영 토큰은 Supabase 가 발급).

    순수 파이썬 hmac 서명. decode_access_token 과 상호호환.
    """
    header = {"alg": "HS256", "typ": "JWT"}
    h = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h}.{p}".encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{h}.{p}.{_b64url_encode(sig)}"


def decode_access_token(
    token: str,
    *,
    secret: Optional[str] = None,
    audience: Optional[str] = DEFAULT_AUDIENCE,
    verify_exp: bool = True,
    leeway: int = 0,
) -> dict[str, Any]:
    """access_token(JWT) 을 HS256 서명 검증하고 클레임(dict)을 반환.

    실패 시 AuthError(또는 하위). 어떤 경우에도 토큰/시크릿 값을 예외에 넣지 않는다.
    - alg 는 반드시 HS256 (alg=none 및 비대칭 토큰 거부).
    - exp/nbf 검사(leeway 초 허용). audience 지정 시, 토큰에 aud 가 있으면 일치 요구.
    """
    if secret is None:
        secret = _jwt_secret()

    if not isinstance(token, str) or token.count(".") != 2:
        raise AuthError("토큰 형식이 올바르지 않습니다.")
    header_b64, payload_b64, sig_b64 = token.split(".")

    try:
        header = json.loads(_b64url_decode(header_b64))
        payload = json.loads(_b64url_decode(payload_b64))
        signature = _b64url_decode(sig_b64)
    except Exception:  # noqa: BLE001 — 디코드 실패는 모두 무효 토큰
        raise AuthError("토큰을 디코드할 수 없습니다.")

    if not isinstance(header, dict) or header.get("alg") != "HS256":
        # alg=none, RS256/ES256 등 비대칭 모두 거부(서명 우회 방지).
        raise AuthError("지원하지 않는 토큰 알고리즘입니다.")
    if not isinstance(payload, dict):
        raise AuthError("토큰 페이로드가 올바르지 않습니다.")

    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    if not hmac.compare_digest(expected, signature):
        raise AuthError("토큰 서명이 유효하지 않습니다.")

    now = int(time.time())
    exp = payload.get("exp")
    if verify_exp and exp is not None:
        try:
            if now > int(exp) + leeway:
                raise AuthError("토큰이 만료되었습니다.")
        except (TypeError, ValueError):
            raise AuthError("토큰 만료시각이 올바르지 않습니다.")
    nbf = payload.get("nbf")
    if nbf is not None:
        try:
            if now + leeway < int(nbf):
                raise AuthError("토큰이 아직 유효하지 않습니다.")
        except (TypeError, ValueError):
            raise AuthError("토큰 nbf 가 올바르지 않습니다.")

    if audience is not None and "aud" in payload:
        aud = payload["aud"]
        auds = aud if isinstance(aud, list) else [aud]
        if audience not in auds:
            raise AuthError("토큰 audience 가 일치하지 않습니다.")

    return payload


# ---------------------------------------------------------------------------
# Supabase Auth REST (회원가입 / 로그인)
# ---------------------------------------------------------------------------
_HTTP_TIMEOUT = 15.0


def _auth_headers() -> dict[str, str]:
    key = _anon_key()
    return {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }


def _safe_error_message(resp: httpx.Response) -> str:
    """Supabase 오류 응답에서 사용자 노출용 메시지만 추출(토큰/민감정보 미포함)."""
    try:
        data = resp.json()
    except Exception:  # noqa: BLE001
        return f"요청이 거부되었습니다(status={resp.status_code})."
    for k in ("msg", "error_description", "error", "message"):
        v = data.get(k) if isinstance(data, dict) else None
        if isinstance(v, str) and v:
            return v
    return f"요청이 거부되었습니다(status={resp.status_code})."


def signup(email: str, password: str) -> dict[str, Any]:
    """Supabase Auth 로 회원가입. 이메일 확인 OFF 전제(MVP)면 세션도 함께 반환될 수 있다.

    반환: Supabase signup 응답(dict). (access_token/refresh_token 포함 가능)
    실패 시 PasswordPolicyError / AuthError.
    """
    email = (email or "").strip()
    if not _valid_email(email):
        raise AuthError("이메일 형식이 올바르지 않습니다.")
    validate_password(password)  # 앱측 1차 검증

    url = f"{_supabase_base_url()}/auth/v1/signup"
    try:
        resp = httpx.post(
            url, headers=_auth_headers(),
            json={"email": email, "password": password},
            timeout=_HTTP_TIMEOUT,
        )
    except httpx.HTTPError:
        raise AuthError("인증 서버에 연결할 수 없습니다.")
    if resp.status_code >= 400:
        raise AuthError(_safe_error_message(resp))
    return resp.json()


def login(email: str, password: str) -> dict[str, Any]:
    """비밀번호 grant 로 로그인. 성공 시 access_token/refresh_token 등 세션 dict 반환.

    실패(자격증명 오류) 시 InvalidCredentials, 설정 누락 시 SupabaseConfigError.
    """
    email = (email or "").strip()
    if not email or not password:
        raise InvalidCredentials("이메일과 비밀번호를 입력하세요.")

    url = f"{_supabase_base_url()}/auth/v1/token?grant_type=password"
    try:
        resp = httpx.post(
            url, headers=_auth_headers(),
            json={"email": email, "password": password},
            timeout=_HTTP_TIMEOUT,
        )
    except httpx.HTTPError:
        raise AuthError("인증 서버에 연결할 수 없습니다.")
    if resp.status_code == 400:
        # 잘못된 자격증명 등 — 상세는 사용자에게 일반화해 전달.
        raise InvalidCredentials("이메일 또는 비밀번호가 올바르지 않습니다.")
    if resp.status_code >= 400:
        raise AuthError(_safe_error_message(resp))
    data = resp.json()
    if not data.get("access_token"):
        raise AuthError("로그인 응답에 액세스 토큰이 없습니다.")
    return data


# ---------------------------------------------------------------------------
# 쿠키 설정/삭제
# ---------------------------------------------------------------------------
def set_auth_cookies(response: Response, access_token: str, refresh_token: Optional[str]) -> None:
    """access/refresh 토큰을 httpOnly·SameSite=Lax 쿠키로 설정(배포 시 Secure)."""
    secure = _is_production()
    response.set_cookie(
        ACCESS_COOKIE, access_token,
        max_age=_ACCESS_MAX_AGE, httponly=True, samesite="lax",
        secure=secure, path="/",
    )
    if refresh_token:
        response.set_cookie(
            REFRESH_COOKIE, refresh_token,
            max_age=_REFRESH_MAX_AGE, httponly=True, samesite="lax",
            secure=secure, path="/",
        )


def clear_auth_cookies(response: Response) -> None:
    """로그아웃: 인증 쿠키 삭제(동일 path/samesite 로 삭제해야 브라우저가 지운다)."""
    secure = _is_production()
    for name in (ACCESS_COOKIE, REFRESH_COOKIE):
        response.delete_cookie(name, path="/", samesite="lax", secure=secure)


# ---------------------------------------------------------------------------
# FastAPI 의존성 — 현재 사용자(owner_id)
# ---------------------------------------------------------------------------
def _owner_id_from_cookie(request: Request) -> str:
    """쿠키 access_token 검증 → sub(owner_id) 문자열. 실패 시 AuthError."""
    token = request.cookies.get(ACCESS_COOKIE)
    if not token:
        raise AuthError("로그인이 필요합니다.")
    claims = decode_access_token(token)
    sub = claims.get("sub")
    if not sub or not isinstance(sub, str):
        raise AuthError("토큰에 사용자 식별자가 없습니다.")
    return sub


def get_current_user(request: Request) -> str:
    """★ 보호 라우트 의존성(API용). 반환값 = owner_id (= Supabase user UUID 문자열).

    사용: `def route(owner_id: str = Depends(get_current_user)): ...`
    미인증/무효/만료 토큰 → HTTP 401. (M3 db 계층에 owner_id 로 그대로 전달)
    """
    try:
        return _owner_id_from_cookie(request)
    except AuthError:
        raise HTTPException(status_code=401, detail="인증이 필요합니다.")


def get_current_user_or_redirect(request: Request) -> str:
    """★ 보호 '페이지' 라우트 의존성. 미인증 시 /login 으로 303 리다이렉트(M5 화면용).

    AuthRedirect 를 register_auth_handlers(app) 가 RedirectResponse 로 변환.
    """
    try:
        return _owner_id_from_cookie(request)
    except AuthError:
        raise AuthRedirect("/login")


def get_optional_user(request: Request) -> Optional[str]:
    """인증돼 있으면 owner_id, 아니면 None(랜딩/대시보드 분기용). 예외를 던지지 않음."""
    try:
        return _owner_id_from_cookie(request)
    except AuthError:
        return None


def register_auth_handlers(app) -> None:
    """AuthRedirect → 303 리다이렉트 예외 핸들러 등록. main.py 에서 1회 호출."""

    @app.exception_handler(AuthRedirect)
    async def _auth_redirect_handler(request: Request, exc: AuthRedirect):  # noqa: ANN202
        return RedirectResponse(exc.location, status_code=303)


# ---------------------------------------------------------------------------
# 라우터 — 회원가입/로그인/로그아웃 (JSON API) + 임시 보호 라우트 /whoami
# ---------------------------------------------------------------------------
# 참고(M5): 아래는 M4 독립 테스트가 가능하도록 한 **JSON API** 다.
#   M5 는 front/templates 의 login/signup 폼 페이지(GET)를 추가하고,
#   그 폼이 이 함수들(signup/login/set_auth_cookies/clear_auth_cookies)을 재사용한다.
router = APIRouter(tags=["auth"])


class Credentials(BaseModel):
    email: str
    password: str


@router.post("/signup")
def signup_route(creds: Credentials, response: Response) -> dict[str, Any]:
    """회원가입. 이메일 확인 OFF 면 세션이 함께 와 자동 로그인(쿠키 설정)."""
    try:
        data = signup(creds.email, creds.password)
    except PasswordPolicyError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except SupabaseConfigError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except AuthError as e:
        raise HTTPException(status_code=400, detail=str(e))

    access = data.get("access_token")
    refresh = data.get("refresh_token")
    if access:  # 이메일 확인 OFF → 즉시 세션
        set_auth_cookies(response, access, refresh)
    user = data.get("user") or {}
    return {"ok": True, "user_id": user.get("id") or data.get("id"),
            "authenticated": bool(access)}


@router.post("/login")
def login_route(creds: Credentials, response: Response) -> dict[str, Any]:
    """로그인 → httpOnly 쿠키 설정."""
    try:
        data = login(creds.email, creds.password)
    except InvalidCredentials as e:
        raise HTTPException(status_code=401, detail=str(e))
    except SupabaseConfigError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except AuthError as e:
        raise HTTPException(status_code=400, detail=str(e))

    set_auth_cookies(response, data["access_token"], data.get("refresh_token"))
    user = data.get("user") or {}
    return {"ok": True, "user_id": user.get("id")}


@router.post("/logout")
def logout_route(response: Response) -> dict[str, Any]:
    """로그아웃 — 쿠키 삭제(토큰 만료/누락이어도 항상 성공)."""
    clear_auth_cookies(response)
    return {"ok": True}


@router.get("/whoami")
def whoami(owner_id: str = Depends(get_current_user)) -> dict[str, Any]:
    """★ 임시 보호 라우트(테스트용). 유효 쿠키면 owner_id 반환, 아니면 401."""
    return {"owner_id": owner_id}
