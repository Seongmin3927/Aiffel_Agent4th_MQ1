"""FastAPI 엔트리 (M5 — 웹 통합 + 템플릿).

M1(파싱)·M2(조편성 엔진)·M3(DB)·M4(인증)을 **라우트 + Jinja2 화면**으로 결합한다.

구성
----
- 정적자산(front/static) · Jinja2 템플릿(front/templates) 마운트.
- 인증(M4): `auth.*` 헬퍼 재사용. **브라우저용 HTML 폼 플로우가 주(主)** 이고,
  M4 의 JSON API 라우터는 경로 충돌을 피해 **`/api/*`** 로 포함한다
  (예: `/api/login`, `/api/signup`, `/api/whoami`). 폼 플로우는 `/login`·`/signup`·`/logout`.
- 보호 데이터 라우트(`/upload`,`/members`,`/grouping`,`/grouping/{id}`)는
  모두 `owner_id = Depends(auth.get_current_user_or_redirect)` + `db = Depends(get_db)` 로
  **소유자 범위**를 강제한다(비로그인은 /login 으로 303).

로컬 실행(이 PC: psycopg DLL 차단 → SQLite 폴백)
    $env:DATABASE_URL = "sqlite:///./dev.db"
    uvicorn back.main:app --reload
    # DATABASE_URL 이 sqlite 면 기동 시 테이블을 자동 생성한다(init_schema).

보안(CLAUDE.md): 모든 데이터 쿼리 owner_id 범위, 비로그인 차단, 쿠키 httpOnly,
토큰/비번/개인정보를 로그·URL·템플릿에 남기지 않음, 로그인 실패는 일반 메시지.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from back import auth, db as dbm
from back.db import (
    build_prev_pairs_from_db,
    get_db,
    get_grouping,
    list_assignments,
    list_groupings,
    list_members,
    members_to_records,
    replace_members,
    save_grouping,
)
from back.grouping import assign_groups
from back.parsing import ParsingError, parse_and_merge

# 프로젝트 루트 (back/ 의 부모)
BASE_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = BASE_DIR / "front" / "templates"
STATIC_DIR = BASE_DIR / "front" / "static"

# 업로드 용량 상한(스키마·확장자 검증은 파서가, 용량은 여기서 선제 차단).
MAX_UPLOAD_MB = 5
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024

@asynccontextmanager
async def _lifespan(_app: FastAPI):
    """로컬 데모 편의: DATABASE_URL 이 sqlite 면 기동 시 테이블 자동 생성.

    운영 Postgres 는 DB/schema.sql 로 생성하므로 sqlite 일 때만 init_schema 를 돈다.
    DATABASE_URL 이 없거나(테스트 등) 연결 불가면 조용히 넘어간다(앱은 떠야 함).
    """
    try:
        url = dbm.get_database_url()
        if url.strip().lower().startswith("sqlite"):
            dbm.init_schema()
    except Exception:
        pass
    yield


app = FastAPI(title="청년부 조편성 보조 웹앱", version="0.5.0", lifespan=_lifespan)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

# 인증(M4): 폼 플로우와 경로가 겹치지 않도록 JSON API 는 /api/* 로 포함.
app.include_router(auth.router, prefix="/api")
auth.register_auth_handlers(app)  # AuthRedirect → 303 /login (페이지 의존성용)


# ---------------------------------------------------------------------------
# 렌더 헬퍼 / 통계
# ---------------------------------------------------------------------------
def render(
    request: Request,
    name: str,
    *,
    status_code: int = 200,
    user: Optional[str] = None,
    **ctx: Any,
) -> Response:
    """Jinja2 템플릿 렌더(공통 컨텍스트 user 주입)."""
    ctx["user"] = user
    return templates.TemplateResponse(
        request=request, name=name, context=ctx, status_code=status_code
    )


def _group_stats(records: list[dict], group_no: Optional[int] = None) -> dict[str, Any]:
    """조별 통계(M2 stats 산출식과 동일). GET /grouping/{id} 재구성용."""
    size = len(records)
    male = sum(1 for r in records if r.get("gender") == "M")
    female = sum(1 for r in records if r.get("gender") == "F")
    atts = [r.get("attendance_rate") for r in records if r.get("attendance_rate") is not None]
    ages = [r.get("age") for r in records if r.get("age") is not None]
    return {
        "group_no": group_no,
        "size": size,
        "male": male,
        "female": female,
        "gender_unknown": size - male - female,
        "avg_attendance": round(sum(atts) / len(atts), 4) if atts else None,
        "avg_age": round(sum(ages) / len(ages), 2) if ages else None,
    }


def _view_from_result(result: dict) -> list[dict]:
    """M2 assign_groups 출력 → 템플릿 view(list of {group_no, members, stats})."""
    view = []
    for grp, st in zip(result["groups"], result["stats"]):
        view.append({"group_no": st.get("group_no"), "members": grp, "stats": st})
    return view


# ---------------------------------------------------------------------------
# 공개 페이지 / 인증 (HTML 폼 플로우)
# ---------------------------------------------------------------------------
@app.get("/healthz")
def healthz() -> JSONResponse:
    """헬스체크. 배포(Render)·로컬 공통."""
    return JSONResponse({"status": "ok"})


@app.get("/")
def index(request: Request, user: Optional[str] = Depends(auth.get_optional_user)) -> Response:
    """랜딩/대시보드. 로그인 여부로 분기(get_optional_user 는 예외 없음)."""
    return render(request, "index.html", user=user)


@app.get("/login")
def login_page(request: Request, user: Optional[str] = Depends(auth.get_optional_user)) -> Response:
    return render(request, "login.html", user=user)


@app.post("/login")
def login_submit(
    request: Request,
    email: str = Form(""),
    password: str = Form(""),
) -> Response:
    """폼 로그인 → 성공 시 httpOnly 쿠키 설정 + 303 리다이렉트. 실패는 일반 메시지."""
    email = (email or "").strip()
    if not email or not password:
        return render(
            request, "login.html",
            error="이메일과 비밀번호를 모두 입력해 주세요.", email=email, status_code=400,
        )
    try:
        data = auth.login(email, password)
    except auth.SupabaseConfigError:
        return render(
            request, "login.html",
            error="인증 서버가 설정되지 않았습니다. 관리자에게 문의해 주세요.",
            email=email, status_code=503,
        )
    except auth.AuthError:
        # InvalidCredentials 포함 — 계정 존재 여부를 노출하지 않는 일반 메시지.
        return render(
            request, "login.html",
            error="이메일 또는 비밀번호가 올바르지 않습니다.", email=email, status_code=401,
        )
    resp = RedirectResponse("/", status_code=303)
    auth.set_auth_cookies(resp, data["access_token"], data.get("refresh_token"))
    return resp


@app.get("/signup")
def signup_page(request: Request, user: Optional[str] = Depends(auth.get_optional_user)) -> Response:
    return render(request, "signup.html", user=user)


@app.post("/signup")
def signup_submit(
    request: Request,
    email: str = Form(""),
    password: str = Form(""),
) -> Response:
    """폼 회원가입(가입 개방). 이메일 확인 OFF(MVP)면 세션이 와 자동 로그인."""
    email = (email or "").strip()
    if not email or not password:
        return render(
            request, "signup.html",
            error="이메일과 비밀번호를 모두 입력해 주세요.", email=email, status_code=400,
        )
    try:
        data = auth.signup(email, password)
    except auth.PasswordPolicyError as e:
        # 비밀번호 정책 안내는 계정 존재 여부와 무관 → 그대로 노출 가능(도움말).
        return render(request, "signup.html", error=str(e), email=email, status_code=400)
    except auth.SupabaseConfigError:
        return render(
            request, "signup.html",
            error="인증 서버가 설정되지 않았습니다. 관리자에게 문의해 주세요.",
            email=email, status_code=503,
        )
    except auth.AuthError:
        # 중복 가입 등 — 계정 존재 여부 노출 금지(일반 메시지).
        return render(
            request, "signup.html",
            error="가입에 실패했습니다. 입력을 확인하거나 다른 이메일을 사용해 주세요.",
            email=email, status_code=400,
        )

    access = data.get("access_token")
    if access:  # 이메일 확인 OFF → 즉시 세션
        resp = RedirectResponse("/", status_code=303)
        auth.set_auth_cookies(resp, access, data.get("refresh_token"))
        return resp
    # 이메일 확인 ON 환경(비 MVP) → 로그인 페이지로 안내.
    return render(
        request, "login.html",
        notice="가입이 완료되었습니다. 로그인해 주세요.", email=email,
    )


@app.post("/logout")
def logout_submit() -> Response:
    """로그아웃 — 쿠키 삭제 후 홈으로."""
    resp = RedirectResponse("/", status_code=303)
    auth.clear_auth_cookies(resp)
    return resp


# ---------------------------------------------------------------------------
# 보호 데이터 라우트 (모두 owner_id 범위 + get_db)
# ---------------------------------------------------------------------------
@app.get("/upload")
def upload_page(
    request: Request,
    owner_id: str = Depends(auth.get_current_user_or_redirect),
) -> Response:
    return render(request, "upload.html", user=owner_id)


@app.post("/upload")
async def upload_submit(
    request: Request,
    owner_id: str = Depends(auth.get_current_user_or_redirect),
    db: Session = Depends(get_db),
    members_file: Optional[UploadFile] = File(None),
    attendance_file: Optional[UploadFile] = File(None),
) -> Response:
    """인적사항·출석부 2파일 → parse_and_merge → replace_members(소유자 범위).

    파싱 예외(ParsingError 4종)는 **저장 전** 잡아 FR-5 사용자 안내로 변환한다.
    어느 파일이 members/attendance 인지는 폼이 구분해 전달(파서는 자동판별 안 함).
    업로드는 **현재 명단을 교체**한다(서로 다른 청년부가 한 계정에서 섞이지 않도록).
    기존 행은 비활성화만 하므로 과거 편성·'이전 조' 기록은 보존된다.
    """
    if (members_file is None or attendance_file is None
            or not members_file.filename or not attendance_file.filename):
        return render(
            request, "upload.html", user=owner_id,
            error="인적사항 파일과 출석부 파일을 모두 선택해 주세요.", status_code=400,
        )

    members_bytes = await members_file.read()
    attendance_bytes = await attendance_file.read()
    for data_bytes, label in ((members_bytes, "인적사항"), (attendance_bytes, "출석부")):
        if not data_bytes:
            return render(
                request, "upload.html", user=owner_id,
                error=f"{label} 파일이 비어 있습니다.", status_code=400,
            )
        if len(data_bytes) > MAX_UPLOAD_BYTES:
            return render(
                request, "upload.html", user=owner_id,
                error=f"{label} 파일이 너무 큽니다(최대 {MAX_UPLOAD_MB}MB).", status_code=400,
            )

    try:
        records = parse_and_merge(members_bytes, attendance_bytes)
    except ParsingError as e:
        # 저장 전 거부(FR-5). 예외 메시지는 파일 처리 안내만 포함(개인정보 없음).
        return render(
            request, "upload.html", user=owner_id,
            error=f"업로드 파일을 처리할 수 없습니다: {e}", status_code=400,
        )

    replace_members(db, owner_id, records)  # 현재 명단 교체(이력 보존). 요청 끝에 commit
    return RedirectResponse("/members?uploaded=1", status_code=303)


@app.get("/members")
def members_page(
    request: Request,
    owner_id: str = Depends(auth.get_current_user_or_redirect),
    db: Session = Depends(get_db),
) -> Response:
    members = [m.to_record() for m in list_members(db, owner_id)]
    notice = "업로드가 완료되었습니다." if request.query_params.get("uploaded") else None
    return render(request, "members.html", user=owner_id, members=members, notice=notice)


@app.get("/grouping")
def grouping_page(
    request: Request,
    owner_id: str = Depends(auth.get_current_user_or_redirect),
    db: Session = Depends(get_db),
) -> Response:
    members = list_members(db, owner_id)
    history = list_groupings(db, owner_id)
    return render(
        request, "grouping.html", user=owner_id,
        member_count=len(members), history=history, num_groups=None,
    )


@app.post("/grouping")
def grouping_submit(
    request: Request,
    owner_id: str = Depends(auth.get_current_user_or_redirect),
    db: Session = Depends(get_db),
    num_groups: str = Form(""),
) -> Response:
    """조 개수 → assign_groups(이전 쌍 P 반영) → save_grouping → 결과·통계 렌더.

    k 오류(공백/비정수/0·음수/인원 초과)는 안내로 변환(FR-5 / G-3), 크래시 없음.
    """
    members = list_members(db, owner_id)
    member_count = len(members)
    history = list_groupings(db, owner_id)

    def _form_error(msg: str, code: int = 400) -> Response:
        return render(
            request, "grouping.html", user=owner_id,
            member_count=member_count, history=history, num_groups=num_groups,
            error=msg, status_code=code,
        )

    try:
        k = int(str(num_groups).strip())
    except (TypeError, ValueError):
        return _form_error("조 개수를 숫자로 입력해 주세요.")
    if member_count == 0:
        return _form_error("먼저 명단을 업로드해 주세요.")

    records = members_to_records(members)
    prev_pairs = build_prev_pairs_from_db(db, owner_id)  # 직전 편성 쌍(없으면 set())
    try:
        result = assign_groups(records, k, prev_pairs=prev_pairs)
    except ValueError as e:
        return _form_error(str(e))

    grouping = save_grouping(db, owner_id, result, members)
    view = _view_from_result(result)
    total = sum(len(v["members"]) for v in view)
    return render(
        request, "result.html", user=owner_id,
        view=view, total=total, grouping_id=grouping.id,
        notice="편성이 저장되었습니다.",
    )


@app.get("/grouping/{grouping_id}")
def grouping_detail(
    request: Request,
    grouping_id: str,
    owner_id: str = Depends(auth.get_current_user_or_redirect),
    db: Session = Depends(get_db),
) -> Response:
    """저장된 편성 1건 조회(소유자 범위 — 타 소유자/없음/잘못된 id → 404)."""
    try:
        grouping = get_grouping(db, owner_id, grouping_id)
    except ValueError:
        grouping = None  # 잘못된 UUID 형식
    if grouping is None:
        raise HTTPException(status_code=404, detail="편성을 찾을 수 없습니다.")

    members = list_members(db, owner_id, active_only=False)
    by_id = {str(m.id): m for m in members}
    groups_map: dict[int, list[dict]] = {}
    for a in list_assignments(db, owner_id, grouping.id):
        m = by_id.get(str(a.member_id))
        if m is not None:
            groups_map.setdefault(a.group_no, []).append(m.to_record())

    view = [
        {"group_no": gno, "members": groups_map[gno], "stats": _group_stats(groups_map[gno], gno)}
        for gno in sorted(groups_map)
    ]
    total = sum(len(v["members"]) for v in view)
    return render(
        request, "result.html", user=owner_id,
        view=view, total=total, grouping_id=grouping.id,
    )
