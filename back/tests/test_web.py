"""M5 웹 통합 테스트 (FastAPI TestClient).

라이브 Supabase/Postgres 없이 **항상** 돈다:
- 인증 의존성(`auth.get_current_user_or_redirect`)을 테스트 owner_id 로 override,
- `get_db` 를 in-memory SQLite 세션으로 override (M3/M4 방식),
→ 미인증 차단(FR-2) · 업로드→명단(FR-3/4) · 편성→결과·통계(FR-6/7/8) ·
  재실행 이전중복 반영(FR-9) · 잘못된 입력 안내(FR-5/G-3) · 소유자 격리(FR-10/G-4) 검증.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from back import auth
from back.db import (
    Base,
    build_prev_pairs_from_db,
    get_db,
    list_groupings,
    list_members,
)
from back.main import app

OWNER_A = "11111111-1111-1111-1111-111111111111"
OWNER_B = "22222222-2222-2222-2222-222222222222"

SAMPLE_DIR = Path(__file__).resolve().parent.parent.parent / "DB" / "sample_data"
MEMBERS_XLSX = SAMPLE_DIR / "members_sample.xlsx"
ATTEND_XLSX = SAMPLE_DIR / "attendance_sample.xlsx"

_XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _make_sessions():
    engine = create_engine(
        "sqlite://",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,  # in-memory DB 를 커넥션 간 공유
    )
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine, expire_on_commit=False, future=True)


@pytest.fixture()
def ctx():
    """인증+DB 의존성을 override 한 TestClient. state['owner'] 로 현재 소유자 전환."""
    engine, Maker = _make_sessions()
    state = {"owner": OWNER_A}

    def _override_get_db():
        session = Maker()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[auth.get_current_user_or_redirect] = lambda: state["owner"]
    client = TestClient(app)
    try:
        yield SimpleNamespace(client=client, Maker=Maker, state=state)
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _upload_sample(client) -> "object":
    with open(MEMBERS_XLSX, "rb") as f:
        mb = f.read()
    with open(ATTEND_XLSX, "rb") as f:
        ab = f.read()
    return client.post(
        "/upload",
        files={
            "members_file": ("members_sample.xlsx", mb, _XLSX_MIME),
            "attendance_file": ("attendance_sample.xlsx", ab, _XLSX_MIME),
        },
        follow_redirects=False,
    )


# ---------------------------------------------------------------------------
# FR-2 / G-2: 비로그인 보호 라우트 차단
# ---------------------------------------------------------------------------
def test_protected_routes_redirect_when_unauthenticated():
    """인증 의존성을 override 하지 않으면(실제 의존성) 미인증은 303 /login."""
    engine, Maker = _make_sessions()

    def _override_get_db():
        session = Maker()
        try:
            yield session
            session.commit()
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override_get_db  # auth 는 override 안 함
    try:
        client = TestClient(app)
        for path in ("/members", "/upload", "/grouping"):
            r = client.get(path, follow_redirects=False)
            assert r.status_code == 303, path
            assert r.headers["location"] == "/login"
        # 상태변경 POST 도 차단
        r = client.post("/grouping", data={"num_groups": "3"}, follow_redirects=False)
        assert r.status_code == 303
        r = client.get("/grouping/11111111-1111-1111-1111-111111111111",
                       follow_redirects=False)
        assert r.status_code == 303
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_public_pages_render():
    """랜딩/로그인/가입 폼은 비로그인도 200 렌더."""
    client = TestClient(app)
    for path in ("/", "/login", "/signup", "/healthz"):
        assert client.get(path).status_code == 200


def test_login_form_validation_empty_fields():
    """빈 입력은 서버에서도 검증(500 아님) — G-2."""
    client = TestClient(app)
    r = client.post("/login", data={"email": "", "password": ""}, follow_redirects=False)
    assert r.status_code == 400
    assert "이메일과 비밀번호" in r.text


# ---------------------------------------------------------------------------
# FR-3/4: 업로드 → 명단 표시
# ---------------------------------------------------------------------------
def test_upload_then_members_listed(ctx):
    r = _upload_sample(ctx.client)
    assert r.status_code == 303
    assert "/members" in r.headers["location"]

    r2 = ctx.client.get("/members")
    assert r2.status_code == 200
    assert "총 44명" in r2.text          # M1 더미 = 44명
    assert "서연우" in r2.text           # 알려진 이름

    # DB 에도 소유자 범위로 저장됐는지 확인
    with ctx.Maker() as s:
        assert len(list_members(s, OWNER_A)) == 44


def test_upload_missing_column_rejected_before_save(ctx):
    """필수 컬럼 누락 파일 → 저장 전 거부 + 안내(FR-5)."""
    bad_members = "이름,나이\n홍길동,30\n박영희,28\n".encode("utf-8")
    with open(ATTEND_XLSX, "rb") as f:
        ab = f.read()
    r = ctx.client.post(
        "/upload",
        files={
            "members_file": ("bad.csv", bad_members, "text/csv"),
            "attendance_file": ("attendance_sample.xlsx", ab, _XLSX_MIME),
        },
        follow_redirects=False,
    )
    assert r.status_code == 400
    assert "처리할 수 없습니다" in r.text
    with ctx.Maker() as s:   # 저장 전 거부 → 멤버 0
        assert list_members(s, OWNER_A) == []


def test_upload_missing_file_rejected(ctx):
    r = ctx.client.post(
        "/upload",
        files={"members_file": ("m.xlsx", b"PK\x03\x04dummy", _XLSX_MIME)},
        follow_redirects=False,
    )
    assert r.status_code == 400
    assert "모두 선택" in r.text


# ---------------------------------------------------------------------------
# FR-6/7/8: 편성 실행 → 결과·통계 렌더
# ---------------------------------------------------------------------------
def test_grouping_run_renders_result_and_stats(ctx):
    _upload_sample(ctx.client)
    r = ctx.client.post("/grouping", data={"num_groups": "6"}, follow_redirects=False)
    assert r.status_code == 200
    assert "조편성 결과" in r.text
    assert "1조" in r.text and "6조" in r.text
    assert "평균 출석률" in r.text        # 조별 통계 표시(FR-8)
    assert "총 44명" in r.text

    with ctx.Maker() as s:               # 저장됨(FR-9)
        groupings = list_groupings(s, OWNER_A)
        assert len(groupings) == 1
        assert groupings[0].num_groups == 6


def test_grouping_rerun_reflects_previous_pairs(ctx):
    """1회 실행 후 직전 편성 쌍 P 가 구성 → 재실행이 이전 중복을 반영(FR-9)."""
    _upload_sample(ctx.client)
    ctx.client.post("/grouping", data={"num_groups": "6"})
    with ctx.Maker() as s:
        prev = build_prev_pairs_from_db(s, OWNER_A)
        assert len(prev) > 0             # 재실행 시 assign_groups 에 전달될 P

    ctx.client.post("/grouping", data={"num_groups": "6"})
    with ctx.Maker() as s:
        assert len(list_groupings(s, OWNER_A)) == 2


def test_grouping_detail_renders(ctx):
    _upload_sample(ctx.client)
    ctx.client.post("/grouping", data={"num_groups": "6"})
    with ctx.Maker() as s:
        gid = list_groupings(s, OWNER_A)[0].id
    r = ctx.client.get(f"/grouping/{gid}")
    assert r.status_code == 200
    assert "조편성 결과" in r.text
    assert "총 44명" in r.text


# ---------------------------------------------------------------------------
# FR-5 / G-3: 잘못된 조 개수 안내
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("value", ["abc", "", "0", "-3", "999"])
def test_grouping_invalid_k_shows_guidance(ctx, value):
    _upload_sample(ctx.client)
    r = ctx.client.post("/grouping", data={"num_groups": value}, follow_redirects=False)
    assert r.status_code == 400
    # 크래시(500)·빈 조 없이 폼으로 되돌아와 안내
    assert "조편성 실행" in r.text
    with ctx.Maker() as s:               # 잘못된 실행은 저장되지 않음
        assert list_groupings(s, OWNER_A) == []


def test_grouping_without_members_guides_upload(ctx):
    r = ctx.client.post("/grouping", data={"num_groups": "3"}, follow_redirects=False)
    assert r.status_code == 400
    assert "명단을 업로드" in r.text


# ---------------------------------------------------------------------------
# FR-10 / G-4: 소유자 격리
# ---------------------------------------------------------------------------
def test_other_owner_grouping_is_404(ctx):
    _upload_sample(ctx.client)                      # A 로 업로드
    ctx.client.post("/grouping", data={"num_groups": "6"})
    with ctx.Maker() as s:
        gid = list_groupings(s, OWNER_A)[0].id

    ctx.state["owner"] = OWNER_B                     # 다른 소유자로 전환
    r = ctx.client.get(f"/grouping/{gid}", follow_redirects=False)
    assert r.status_code == 404

    # B 의 명단은 비어 있어야(A 데이터 노출 0)
    r2 = ctx.client.get("/members")
    assert r2.status_code == 200
    assert "총 0명" in r2.text


def test_invalid_grouping_id_is_404(ctx):
    r = ctx.client.get("/grouping/not-a-uuid", follow_redirects=False)
    assert r.status_code == 404
