"""M3 DB 계층 테스트.

기본 검증은 **in-memory SQLite** 로 항상 실행된다(앱 레벨 소유자 격리·왕복·P 재구성).
db.py 의 ORM/리포지토리 코드가 그대로 돌기 때문에 소유자 범위 로직을 실제로 검증한다.

추가로 `DATABASE_URL`(Postgres) 이 설정돼 있으면 동일 왕복을 **실 Postgres** 에도 돌린다
(없으면 skip). 라이브 Postgres 검증은 그 환경에서 수행.
"""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from back import db
from back.db import (
    Base,
    GroupingAssignment,
    build_prev_pairs_from_db,
    get_grouping,
    get_latest_grouping,
    init_schema,
    list_assignments,
    list_groupings,
    list_members,
    members_to_records,
    replace_members,
    save_grouping,
    upsert_members,
)
from back.grouping import assign_groups

OWNER_A = "11111111-1111-1111-1111-111111111111"
OWNER_B = "22222222-2222-2222-2222-222222222222"


# ---------------------------------------------------------------------------
# 픽스처: in-memory SQLite 세션 팩토리
# ---------------------------------------------------------------------------
@pytest.fixture()
def sqlite_sessions():
    engine = create_engine(
        "sqlite://",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,  # in-memory DB 를 커넥션 간 공유
    )
    Base.metadata.create_all(engine)
    from sqlalchemy.orm import sessionmaker

    Maker = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    yield Maker
    engine.dispose()


def _sample_records(tag: str) -> list[dict]:
    """소규모 결정적 레코드 — 성별/나이/출석률/기존조 포함."""
    base = [
        {"name": f"{tag}-가", "gender": "M", "age": 27, "birth_year": None,
         "attendance_rate": 0.9, "prev_group": "1조"},
        {"name": f"{tag}-나", "gender": "F", "age": 31, "birth_year": None,
         "attendance_rate": 0.5, "prev_group": "1조"},
        {"name": f"{tag}-다", "gender": "M", "age": 29, "birth_year": None,
         "attendance_rate": 0.7, "prev_group": "2조"},
        {"name": f"{tag}-라", "gender": "F", "age": 35, "birth_year": None,
         "attendance_rate": 0.3, "prev_group": "2조"},
        {"name": f"{tag}-마", "gender": "M", "age": 40, "birth_year": None,
         "attendance_rate": 0.6, "prev_group": "3조"},
        {"name": f"{tag}-바", "gender": "F", "age": 33, "birth_year": None,
         "attendance_rate": 0.8, "prev_group": "3조"},
    ]
    return base


# ---------------------------------------------------------------------------
# 멤버 저장/조회 + 소유자 격리
# ---------------------------------------------------------------------------
def test_members_roundtrip_and_owner_isolation(sqlite_sessions):
    Maker = sqlite_sessions

    with Maker.begin() as s:
        upsert_members(s, OWNER_A, _sample_records("A"))
        upsert_members(s, OWNER_B, _sample_records("B"))

    with Maker() as s:
        a = list_members(s, OWNER_A)
        b = list_members(s, OWNER_B)

    assert len(a) == 6 and len(b) == 6
    # A 조회에 B 데이터가 섞이지 않음(소유자 격리)
    assert all(m.name.startswith("A-") for m in a)
    assert all(m.name.startswith("B-") for m in b)
    assert {m.name for m in a}.isdisjoint({m.name for m in b})

    # 왕복: 레코드 키/값 보존
    rec = members_to_records(a)
    byname = {r["name"]: r for r in rec}
    assert byname["A-가"]["gender"] == "M"
    assert byname["A-가"]["age"] == 27
    assert abs(byname["A-가"]["attendance_rate"] - 0.9) < 1e-9
    assert byname["A-가"]["prev_group"] == "1조"
    assert set(rec[0].keys()) == {
        "name", "gender", "age", "birth_year", "attendance_rate", "prev_group",
    }


def test_upsert_updates_not_duplicates(sqlite_sessions):
    Maker = sqlite_sessions

    with Maker.begin() as s:
        upsert_members(s, OWNER_A, _sample_records("A"))
    # 같은 이름 재업로드(값 변경) → 갱신, 중복 생성 없음
    with Maker.begin() as s:
        upsert_members(s, OWNER_A, [
            {"name": "A-가", "gender": "M", "age": 28,
             "attendance_rate": 0.95, "prev_group": "1조"},
        ])

    with Maker() as s:
        a = list_members(s, OWNER_A)
        ga = next(m for m in a if m.name == "A-가")

    assert len(a) == 6  # 중복 안 생김
    assert ga.age == 28
    assert abs(float(ga.attendance_rate) - 0.95) < 1e-9


def test_replace_members_swaps_roster_but_keeps_history(sqlite_sessions):
    """업로드 교체: 다른 청년부로 교체하면 현재 명단은 새 그룹만,
    과거 편성·'이전 조' 기록은 보존(비활성화 방식)."""
    Maker = sqlite_sessions

    # 1) A 청년부 업로드 후 편성 저장(이력 생성)
    with Maker.begin() as s:
        replace_members(s, OWNER_A, _sample_records("A"))
    with Maker.begin() as s:
        members = list_members(s, OWNER_A)
        result = assign_groups(members_to_records(members), 2, seed=7)
        save_grouping(s, OWNER_A, result, members)

    # 2) 다른 청년부 B 로 교체 업로드
    with Maker.begin() as s:
        replace_members(s, OWNER_A, _sample_records("B"))

    with Maker() as s:
        active = list_members(s, OWNER_A)                    # 기본 active_only=True
        allm = list_members(s, OWNER_A, active_only=False)

    # 현재 명단은 B 만(두 청년부가 섞이지 않음)
    assert len(active) == 6
    assert all(m.name.startswith("B-") for m in active)
    assert not any(m.name.startswith("A-") for m in active)
    # A 는 삭제가 아니라 비활성화로 남음(이력 보존)
    assert any(m.name.startswith("A-") and not m.active for m in allm)
    assert len(allm) == 12  # A(비활성) 6 + B(활성) 6

    # 3) '이전 조' 기록 보존: 최근 편성(A)의 같은 조 쌍이 그대로 재구성됨
    with Maker() as s:
        pairs = build_prev_pairs_from_db(s, OWNER_A)
    assert len(pairs) > 0
    assert all(isinstance(p, frozenset) and len(p) == 2 for p in pairs)
    names_in_pairs = set().union(*pairs)
    assert all(n.startswith("A-") for n in names_in_pairs)  # A 멤버 이름으로 보존


def test_replace_members_same_group_reactivates(sqlite_sessions):
    """같은 청년부를 다시 올리면 기존 행을 재활성화·갱신(중복 없음, 동일 id)."""
    Maker = sqlite_sessions
    with Maker.begin() as s:
        first = replace_members(s, OWNER_A, _sample_records("A"))
        first_ids = {m.name: m.id for m in first}
    with Maker.begin() as s:
        replace_members(s, OWNER_A, _sample_records("A"))
    with Maker() as s:
        a = list_members(s, OWNER_A)
        allm = list_members(s, OWNER_A, active_only=False)
    assert len(a) == 6 and len(allm) == 6       # 중복 생성 없음
    assert all(m.active for m in a)
    assert {m.name: m.id for m in a} == first_ids  # 동일 id 유지(이력 FK 보존)


# ---------------------------------------------------------------------------
# 조편성 저장(M2 출력) + 소유자 격리 + P 재구성
# ---------------------------------------------------------------------------
def test_save_grouping_and_prev_pairs(sqlite_sessions):
    Maker = sqlite_sessions

    with Maker.begin() as s:
        upsert_members(s, OWNER_A, _sample_records("A"))
        upsert_members(s, OWNER_B, _sample_records("B"))

    # A 의 멤버로 편성 실행 → 저장
    with Maker.begin() as s:
        members = list_members(s, OWNER_A)
        records = members_to_records(members)
        result = assign_groups(records, 2, seed=7)
        grouping = save_grouping(s, OWNER_A, result, members)
        gid = grouping.id

    # 저장 검증: groupings/score/params, assignments 개수·group_no 범위
    with Maker() as s:
        g = get_grouping(s, OWNER_A, gid)
        assert g is not None
        assert g.num_groups == 2
        assert g.score is not None
        assert g.params["seed"] == 7
        assert "weights" in g.params and "cost_breakdown" in g.params

        assigns = list_assignments(s, OWNER_A, gid)
        assert len(assigns) == 6
        assert {a.group_no for a in assigns} == {1, 2}
        # 저장된 group_no 가 result["assignment"] 와 일치
        by_member = {a.member_id: a.group_no for a in assigns}
        for m, gno in zip(members, result["assignment"]):
            assert by_member[m.id] == gno

    # 소유자 격리: B 는 A 의 grouping 을 조회/배정 접근 불가
    with Maker() as s:
        assert get_grouping(s, OWNER_B, gid) is None
        assert list_groupings(s, OWNER_B) == []
        assert list_assignments(s, OWNER_B, gid) == []
        assert get_latest_grouping(s, OWNER_B) is None

    # P 재구성: A 의 직전 편성에서 '같은 조 쌍' 집합이 나오고 B 는 빈 집합
    with Maker() as s:
        pairs_a = build_prev_pairs_from_db(s, OWNER_A)
        pairs_b = build_prev_pairs_from_db(s, OWNER_B)

    assert pairs_b == set()
    assert len(pairs_a) > 0
    assert all(isinstance(p, frozenset) and len(p) == 2 for p in pairs_a)
    # 재구성된 쌍은 실제 같은 조에 속한 이름들로만 구성(검증: 조별 쌍 수 합과 일치)
    group_rosters: dict[int, set[str]] = {}
    with Maker() as s:
        assigns = list_assignments(s, OWNER_A, gid)
        members = list_members(s, OWNER_A)
    id_to_name = {m.id: m.name for m in members}
    for a in assigns:
        group_rosters.setdefault(a.group_no, set()).add(id_to_name[a.member_id])
    expected = 0
    for roster in group_rosters.values():
        n = len(roster)
        expected += n * (n - 1) // 2
    assert len(pairs_a) == expected

    # 재구성한 P 를 다음 편성에 넘기면 엔진이 받아들인다(계약 호환)
    with Maker() as s:
        members = list_members(s, OWNER_A)
        records = members_to_records(members)
        P = build_prev_pairs_from_db(s, OWNER_A)
        result2 = assign_groups(records, 2, prev_pairs=P, seed=3)
    assert result2["prev_pairs_total"] == len(P)


def test_prev_pairs_empty_when_no_history(sqlite_sessions):
    Maker = sqlite_sessions
    with Maker.begin() as s:
        upsert_members(s, OWNER_A, _sample_records("A"))
    with Maker() as s:
        assert build_prev_pairs_from_db(s, OWNER_A) == set()
        assert get_latest_grouping(s, OWNER_A) is None


def test_save_grouping_rejects_length_mismatch(sqlite_sessions):
    Maker = sqlite_sessions
    with Maker.begin() as s:
        upsert_members(s, OWNER_A, _sample_records("A"))
    with Maker() as s:
        members = list_members(s, OWNER_A)
        bad = {"assignment": [1, 2], "num_groups": 2, "cost": 0.0}
        with pytest.raises(ValueError):
            save_grouping(s, OWNER_A, bad, members)


def test_save_grouping_rejects_foreign_members(sqlite_sessions):
    """다른 소유자의 Member 를 섞어 저장하려 하면 거부(소유자 통제)."""
    Maker = sqlite_sessions
    with Maker.begin() as s:
        upsert_members(s, OWNER_A, _sample_records("A"))
        upsert_members(s, OWNER_B, _sample_records("B"))
    with Maker() as s:
        members = list_members(s, OWNER_A)
        result = assign_groups(members_to_records(members), 2, seed=1)
        with pytest.raises(ValueError):
            # owner_id=B 로 A 의 멤버를 저장 시도
            save_grouping(s, OWNER_B, result, members)


# ---------------------------------------------------------------------------
# .env 로더
# ---------------------------------------------------------------------------
def test_load_dotenv_parses_and_no_override(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text(
        '# comment\nDATABASE_URL="postgresql+psycopg://u:p@localhost:5432/groupingdb"\n'
        "APP_ENV=local\n\nBAD LINE\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("APP_ENV", "production")  # 이미 있는 값은 유지돼야
    loaded = db.load_dotenv(env)
    assert loaded["DATABASE_URL"].endswith("/groupingdb")
    assert os.environ["DATABASE_URL"].endswith("/groupingdb")
    assert os.environ["APP_ENV"] == "production"  # override=False


# ---------------------------------------------------------------------------
# DB-gated: 실 Postgres 왕복 (DATABASE_URL 있을 때만)
# ---------------------------------------------------------------------------
_LIVE_URL = os.environ.get("DATABASE_URL")


@pytest.mark.skipif(not _LIVE_URL, reason="DATABASE_URL 미설정 — 라이브 Postgres 검증 skip")
def test_live_postgres_roundtrip():
    from sqlalchemy.orm import sessionmaker

    engine = db.make_engine(_LIVE_URL)
    init_schema(engine)  # 테이블 없으면 생성(실환경은 DB/schema.sql 적용 권장)
    Maker = sessionmaker(bind=engine, expire_on_commit=False, future=True)

    owner = str(uuid.uuid4())
    other = str(uuid.uuid4())
    try:
        with Maker.begin() as s:
            upsert_members(s, owner, _sample_records("A"))
        with Maker.begin() as s:
            members = list_members(s, owner)
            result = assign_groups(members_to_records(members), 2, seed=5)
            g = save_grouping(s, owner, result, members)
            gid = g.id
        with Maker() as s:
            assert len(list_assignments(s, owner, gid)) == 6
            assert get_grouping(s, other, gid) is None  # 소유자 격리
            assert len(build_prev_pairs_from_db(s, owner)) > 0
    finally:
        # 테스트 소유자 데이터 정리(타 데이터 보존)
        with Maker.begin() as s:
            for oid in (owner, other):
                s.query(GroupingAssignment).filter_by(owner_id=uuid.UUID(oid)).delete()
            from back.db import Grouping, Member
            for oid in (owner, other):
                s.query(Grouping).filter_by(owner_id=uuid.UUID(oid)).delete()
                s.query(Member).filter_by(owner_id=uuid.UUID(oid)).delete()
        engine.dispose()
