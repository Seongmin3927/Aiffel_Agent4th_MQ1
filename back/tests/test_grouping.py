"""M2 조편성 엔진 독립 테스트.

실행(루트에서):  .\\.venv\\Scripts\\python.exe -m pytest -q

검증 항목(WORK_UNITS M2 "독립 테스트"):
 (1) 조 크기 균등(최대-최소 ≤ 1)
 (2) 성비/출석률/나이 편차가 무작위 배정 대비 감소
 (3) P(또는 prev_group) 반영 시 '같은 조 이전 쌍 수'가 무시했을 때보다 감소
 (4) seed 고정 시 결과 재현
추가: None 방어(성별/나이/출석률 결측)로 크래시하지 않음.
더미(DB/sample_data)를 parse_and_merge 로 넣는 경로도 검증(있을 때만).
"""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from back.grouping import (
    DEFAULT_WEIGHTS,
    assign_groups,
    build_prev_pairs,
    score_assignment,
)

ROOT = Path(__file__).resolve().parents[2]
MEMBERS_XLSX = ROOT / "DB" / "sample_data" / "members_sample.xlsx"
ATTEND_XLSX = ROOT / "DB" / "sample_data" / "attendance_sample.xlsx"
_have_samples = MEMBERS_XLSX.exists() and ATTEND_XLSX.exists()


# ---------------------------------------------------------------------------
# 목업 멤버 (결정적 — 더미 없이도 테스트 가능)
# ---------------------------------------------------------------------------


def make_members(n: int = 40) -> list[dict]:
    """균형 잡기 좋은 다양성(성별/나이/출석률/이전조)을 가진 결정적 멤버."""
    prev = ["1조", "2조", "3조", "4조"]
    per = max(1, n // len(prev))
    out: list[dict] = []
    for i in range(n):
        out.append(
            {
                "name": f"m{i:02d}",
                "gender": "M" if i % 2 == 0 else "F",
                "age": 20 + (i % 15),
                "birth_year": None,
                "attendance_rate": round((i % 10) / 10.0, 2),  # 0.0 ~ 0.9
                "prev_group": prev[min(i // per, len(prev) - 1)],
            }
        )
    return out


def _random_even(n: int, k: int, rng: random.Random) -> list[int]:
    idx = list(range(n))
    rng.shuffle(idx)
    assign = [0] * n
    for pos, i in enumerate(idx):
        assign[i] = pos % k
    return assign


def _sizes(result: dict) -> list[int]:
    return [len(g) for g in result["groups"]]


# ---------------------------------------------------------------------------
# (1) 조 크기 균등
# ---------------------------------------------------------------------------


def test_group_sizes_balanced():
    members = make_members(40)
    res = assign_groups(members, 4, seed=1)
    sizes = _sizes(res)
    assert sum(sizes) == 40
    assert max(sizes) - min(sizes) <= 1
    # stats 의 size 와 groups 길이가 일치
    assert [s["size"] for s in res["stats"]] == sizes


def test_group_sizes_balanced_uneven():
    members = make_members(41)  # 41/4 → 11,10,10,10
    res = assign_groups(members, 4, seed=2)
    sizes = _sizes(res)
    assert sum(sizes) == 41
    assert max(sizes) - min(sizes) <= 1


# ---------------------------------------------------------------------------
# (2) 성비/출석률/나이 편차가 무작위 대비 감소
# ---------------------------------------------------------------------------


def _avg_random_term(members, k, term, trials=20, seed=100):
    rng = random.Random(seed)
    vals = []
    for _ in range(trials):
        a = _random_even(len(members), k, rng)
        vals.append(score_assignment(members, a, k)["cost_breakdown"][term])
    return sum(vals) / len(vals)


@pytest.mark.parametrize("term", ["gender", "att", "age"])
def test_metric_deviation_reduced_vs_random(term):
    """각 지표만 가중해 최적화하면 그 지표 편차가 무작위 평균보다 작아진다."""
    members = make_members(40)
    weights = {kk: (1.0 if kk == term else 0.0) for kk in DEFAULT_WEIGHTS}
    # size 는 항상 유지(스왑이 크기 보존이지만 명시)
    weights["size"] = 1.0
    res = assign_groups(members, 4, weights=weights, seed=7)
    engine_term = res["cost_breakdown"][term]
    rand_term = _avg_random_term(members, 4, term)
    assert engine_term < rand_term
    # 균형이면 거의 0에 가깝다.
    assert engine_term <= rand_term * 0.6


def test_total_cost_beats_random():
    """기본 가중치 총비용이 여러 무작위 후보 최소보다 작거나 같다."""
    members = make_members(40)
    res = assign_groups(members, 4, seed=3)
    rng = random.Random(55)
    rand_costs = [
        score_assignment(members, _random_even(40, 4, rng), 4)["cost"]
        for _ in range(30)
    ]
    assert res["cost"] <= min(rand_costs)


# ---------------------------------------------------------------------------
# (3) 이전 조 중복 최소화
# ---------------------------------------------------------------------------


def test_prev_pairs_reduced_when_considered():
    """prev 가중을 주면 '같은 조 이전 쌍 수'가 무시했을 때보다 감소한다."""
    members = make_members(40)  # 4개 기존조 × 10명
    # 이전 조를 고려(강하게)
    with_prev = assign_groups(
        members, 4, weights={"size": 1, "gender": 0, "att": 0, "age": 0, "prev": 5},
        seed=11,
    )
    # 이전 조를 무시(w_prev=0)
    without_prev = assign_groups(
        members, 4, weights={"size": 1, "gender": 1, "att": 1, "age": 1, "prev": 0},
        seed=11,
    )
    assert with_prev["prev_pairs_total"] > 0
    assert without_prev["prev_pairs_total"] > 0
    assert with_prev["prev_pairs_together"] < without_prev["prev_pairs_together"]


def test_build_prev_pairs_from_prev_group():
    members = make_members(40)
    P = build_prev_pairs(members)
    # 4조 × C(10,2)=45 → 180 쌍
    assert len(P) == 4 * (10 * 9 // 2)
    # 명시적 P 를 넘겨도 동일하게 동작
    res = assign_groups(members, 4, prev_pairs=P, seed=9)
    assert res["prev_pairs_total"] == len(P)


def test_prev_auto_zero_when_no_prev_group():
    """prev_group 이 전부 None 이면 w_prev 자동 0, P=0."""
    members = make_members(20)
    for r in members:
        r["prev_group"] = None
    res = assign_groups(members, 4, seed=5)
    assert res["prev_pairs_total"] == 0
    assert res["weights"]["prev"] == 0.0
    assert res["cost_breakdown"]["prev"] == 0.0


# ---------------------------------------------------------------------------
# (4) 재현성
# ---------------------------------------------------------------------------


def test_seed_reproducible():
    members = make_members(40)
    r1 = assign_groups(members, 5, seed=42)
    r2 = assign_groups(members, 5, seed=42)
    assert r1["assignment"] == r2["assignment"]
    assert r1["cost"] == r2["cost"]


def test_different_seed_valid():
    """다른 seed 여도 유효한 배정(크기 균등·전원 배정)."""
    members = make_members(40)
    r = assign_groups(members, 4, seed=999)
    assert sorted(len(g) for g in r["groups"]) == [10, 10, 10, 10]
    all_names = {m["name"] for g in r["groups"] for m in g}
    assert all_names == {m["name"] for m in members}


# ---------------------------------------------------------------------------
# None 방어 / 엣지
# ---------------------------------------------------------------------------


def test_none_fields_do_not_crash():
    members = make_members(24)
    # 일부 멤버의 성별/나이/출석률을 결측으로
    for i, r in enumerate(members):
        if i % 4 == 0:
            r["gender"] = None
        if i % 4 == 1:
            r["age"] = None
        if i % 4 == 2:
            r["attendance_rate"] = None
    res = assign_groups(members, 4, seed=1)
    assert sum(len(g) for g in res["groups"]) == 24
    # 통계가 결측 조는 None 으로 그레이스풀
    for s in res["stats"]:
        assert s["size"] >= 1
        assert s["male"] + s["female"] + s["gender_unknown"] == s["size"]


def test_all_fields_none_still_runs():
    members = [
        {"name": f"x{i}", "gender": None, "age": None,
         "birth_year": None, "attendance_rate": None, "prev_group": None}
        for i in range(12)
    ]
    res = assign_groups(members, 3, seed=1)
    assert sorted(len(g) for g in res["groups"]) == [4, 4, 4]
    assert res["cost"] == pytest.approx(0.0, abs=1e-6)


def test_invalid_k_raises():
    members = make_members(10)
    with pytest.raises(ValueError):
        assign_groups(members, 0)
    with pytest.raises(ValueError):
        assign_groups(members, -1)
    with pytest.raises(ValueError):
        assign_groups(members, 11)  # k > 인원수
    with pytest.raises(ValueError):
        assign_groups([], 2)


def test_k_equals_one():
    members = make_members(8)
    res = assign_groups(members, 1, seed=1)
    assert len(res["groups"]) == 1
    assert len(res["groups"][0]) == 8
    assert res["stats"][0]["size"] == 8


# ---------------------------------------------------------------------------
# 더미 데이터 경로(있을 때만) — M1 출력 → M2 입력 계약 확인
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not _have_samples, reason="더미 데이터 없음")
def test_with_real_parse_and_merge():
    from back.parsing import parse_and_merge

    members = parse_and_merge(MEMBERS_XLSX, ATTEND_XLSX, ref_year=2026)
    assert len(members) == 44
    res = assign_groups(members, 6, seed=1)
    sizes = sorted(len(g) for g in res["groups"])
    assert sum(sizes) == 44
    assert sizes[-1] - sizes[0] <= 1
    # 통계 필드 존재
    for s in res["stats"]:
        assert {"size", "male", "female", "avg_attendance", "avg_age"} <= set(s)
    # 재현성
    res2 = assign_groups(members, 6, seed=1)
    assert res["assignment"] == res2["assignment"]
