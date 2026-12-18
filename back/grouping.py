"""M2 — 조편성 엔진 (순수 함수).

M1(`parse_and_merge`)이 돌려준 멤버 레코드 리스트를 입력으로 받아
**성비·출석률·나이 균형 + 이전 조원 중복 최소화**를 반영한 조 배정을 만든다.

설계 원칙 (CLAUDE.md / docs 참조):
- DB·웹·인증에 의존하지 않는 **순수 함수**만 둔다(저장/라우트는 M3/M5).
- 개인정보·원본값을 로그로 남기지 않는다(보안 절대원칙).
- 재현 가능해야 한다(`seed` 고정 시 동일 결과).

입력 레코드 키(★M1 출력 계약, `docs/progress/M1_parsing_handoff.md`):
    name:str, gender:'M'|'F'|None, age:int|None, birth_year:int|None,
    attendance_rate:float(0.0~1.0), prev_group:str|None

알고리즘 (TECH_SPEC §2.10, 휴리스틱):
    비용 = Σ 가중치·정규화항
      - w_size : 조 크기 분산
      - w_gender: 조별 성비(남 비율) 편차(분산)
      - w_att  : 조별 평균 출석률 분산
      - w_age  : 조별 평균 나이 분산
      - w_prev : 이전에도 같은 조였던 쌍 수
    절차: random-restart(무작위 균등 분배 후보 여러 개) +
          swap 로컬 탐색(두 멤버 교환이 비용을 낮추면 교환) → 최저 비용 선택.

각 비용항은 **정규화 후** 가중합한다(아래 "정규화" 참고). 기본 가중치는
`DEFAULT_WEIGHTS`, 모두 파라미터로 노출된다.

None 방어:
- gender=None → 성비 집계에서 제외(해당 조에 아는 성별이 0명이면 그 조는 성비항 제외).
- age=None     → 나이 평균에서 제외.
- attendance_rate 가 None/비정상 → 출석률 평균에서 제외(0.0 은 정상값이라 포함).
어느 경우에도 비용 함수가 죽지 않는다(크래시 금지).
"""

from __future__ import annotations

import math
import random
from typing import Any, Iterable

__all__ = [
    "DEFAULT_WEIGHTS",
    "assign_groups",
    "build_prev_pairs",
    "score_assignment",
]

# 기본 가중치 — 모두 동일 비중. 각 항은 아래에서 정규화되므로 서로 비교 가능.
DEFAULT_WEIGHTS: dict[str, float] = {
    "size": 1.0,    # 조 크기 분산
    "gender": 1.0,  # 성비(남 비율) 편차
    "att": 1.0,     # 평균 출석률 분산
    "age": 1.0,     # 평균 나이 분산
    "prev": 1.0,    # 이전에도 같은 조였던 쌍 수
}

_EPS = 1e-9


# ---------------------------------------------------------------------------
# 값/통계 헬퍼
# ---------------------------------------------------------------------------


def _as_number(value: Any) -> float | None:
    """수치형이면 float, 아니면 None. bool/NaN 은 None 취급."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        f = float(value)
        if math.isnan(f):
            return None
        return f
    return None


def _pop_var(values: list[float]) -> float:
    """모분산(population variance). 값이 없으면 0.0."""
    n = len(values)
    if n == 0:
        return 0.0
    mean = sum(values) / n
    return sum((v - mean) ** 2 for v in values) / n


def _extract_features(members: list[dict]):
    """레코드 리스트 → 인덱스 정렬된 feature 배열(순수 데이터)."""
    names: list[str] = []
    genders: list[str | None] = []
    ages: list[float | None] = []
    atts: list[float | None] = []
    for r in members:
        names.append(str(r.get("name")))
        g = r.get("gender")
        genders.append(g if g in ("M", "F") else None)
        ages.append(_as_number(r.get("age")))
        atts.append(_as_number(r.get("attendance_rate")))
    return names, genders, ages, atts


# ---------------------------------------------------------------------------
# 이전 조 쌍 집합 P
# ---------------------------------------------------------------------------


def build_prev_pairs(members: list[dict]) -> set[frozenset]:
    """멤버의 `prev_group`(기존조)로 '작년 같은 조' 쌍 집합 P를 구성.

    같은 `prev_group` 값(공백 제거)을 가진 멤버들끼리 모든 쌍을 만든다(이름 기준).
    `prev_group` 이 전부 None/빈값이면 빈 집합(→ 엔진에서 w_prev 자동 0).
    """
    groups: dict[str, list[str]] = {}
    for r in members:
        pg = r.get("prev_group")
        if pg is None:
            continue
        key = str(pg).strip()
        if not key:
            continue
        groups.setdefault(key, []).append(str(r.get("name")))
    pairs: set[frozenset] = set()
    for roster in groups.values():
        for i in range(len(roster)):
            for j in range(i + 1, len(roster)):
                if roster[i] != roster[j]:
                    pairs.add(frozenset((roster[i], roster[j])))
    return pairs


def _normalize_prev_pairs(prev_pairs: Iterable) -> set[frozenset]:
    """외부에서 받은 P(이름 쌍들의 iterable)를 frozenset 집합으로 정규화."""
    norm: set[frozenset] = set()
    for pair in prev_pairs:
        items = list(pair)
        if len(items) != 2:
            continue
        a, b = str(items[0]), str(items[1])
        if a != b:
            norm.add(frozenset((a, b)))
    return norm


# ---------------------------------------------------------------------------
# 문제 정의(정규화 상수 + 비용 평가)
# ---------------------------------------------------------------------------


class _Problem:
    """멤버·k·가중치·P로부터 정규화 상수를 미리 계산해두고 비용을 평가한다."""

    def __init__(
        self,
        members: list[dict],
        k: int,
        weights: dict | None,
        prev_pairs: set[frozenset],
    ) -> None:
        self.members = members
        self.n = len(members)
        self.k = k
        self.names, self.genders, self.ages, self.atts = _extract_features(members)
        name_to_idx: dict[str, int] = {}
        for i, nm in enumerate(self.names):
            name_to_idx.setdefault(nm, i)  # 동명이인은 첫 레코드 기준(PRD §1.10)

        # 이전 쌍 → 인접 리스트(인덱스). 현재 멤버에 없는 이름은 무시.
        self.adj: list[set[int]] = [set() for _ in range(self.n)]
        num_pairs = 0
        for pair in prev_pairs:
            it = list(pair)
            if len(it) != 2:
                continue
            ia = name_to_idx.get(str(it[0]))
            ib = name_to_idx.get(str(it[1]))
            if ia is None or ib is None or ia == ib:
                continue
            if ib in self.adj[ia]:
                continue
            self.adj[ia].add(ib)
            self.adj[ib].add(ia)
            num_pairs += 1
        self.num_prev_pairs = num_pairs

        # 정규화 상수 ------------------------------------------------------
        known_ages = [a for a in self.ages if a is not None]
        known_atts = [a for a in self.atts if a is not None]
        self.var_age_scale = _pop_var(known_ages) + _EPS
        self.var_att_scale = _pop_var(known_atts) + _EPS
        known_g = [g for g in self.genders if g is not None]
        p_male = (sum(1 for g in known_g if g == "M") / len(known_g)) if known_g else 0.0
        self.gender_scale = p_male * (1.0 - p_male) + _EPS
        self.mean_size = self.n / self.k
        self.size_scale = self.mean_size ** 2 + _EPS
        self.prev_scale = self.num_prev_pairs + _EPS

        # 유효 가중치 ------------------------------------------------------
        self.w: dict[str, float] = dict(DEFAULT_WEIGHTS)
        if weights:
            self.w.update({k2: float(v) for k2, v in weights.items() if k2 in self.w})
        if self.num_prev_pairs == 0:
            # 이전 조 정보가 없으면 w_prev 자동 0 (요구사항).
            self.w["prev"] = 0.0

    # --- 전체 재계산 비용(O(n+|P|)) : 최종 결과/테스트용 ------------------
    def score(self, assign: list[int]) -> tuple[float, dict, int]:
        k = self.k
        gsize = [0] * k
        att_sum = [0.0] * k
        att_cnt = [0] * k
        age_sum = [0.0] * k
        age_cnt = [0] * k
        male = [0] * k
        gcnt = [0] * k
        for i, g in enumerate(assign):
            gsize[g] += 1
            a = self.atts[i]
            if a is not None:
                att_sum[g] += a
                att_cnt[g] += 1
            ag = self.ages[i]
            if ag is not None:
                age_sum[g] += ag
                age_cnt[g] += 1
            gd = self.genders[i]
            if gd is not None:
                gcnt[g] += 1
                if gd == "M":
                    male[g] += 1

        size_term = _pop_var([float(x) for x in gsize]) / self.size_scale
        att_means = [att_sum[g] / att_cnt[g] for g in range(k) if att_cnt[g] > 0]
        att_term = _pop_var(att_means) / self.var_att_scale if len(att_means) > 1 else 0.0
        age_means = [age_sum[g] / age_cnt[g] for g in range(k) if age_cnt[g] > 0]
        age_term = _pop_var(age_means) / self.var_age_scale if len(age_means) > 1 else 0.0
        gfracs = [male[g] / gcnt[g] for g in range(k) if gcnt[g] > 0]
        gender_term = _pop_var(gfracs) / self.gender_scale if len(gfracs) > 1 else 0.0
        prev_together = self._count_prev_together(assign)
        prev_term = prev_together / self.prev_scale

        breakdown = {
            "size": size_term,
            "gender": gender_term,
            "att": att_term,
            "age": age_term,
            "prev": prev_term,
        }
        w = self.w
        cost = (
            w["size"] * size_term
            + w["gender"] * gender_term
            + w["att"] * att_term
            + w["age"] * age_term
            + w["prev"] * prev_term
        )
        return cost, breakdown, prev_together

    def _count_prev_together(self, assign: list[int]) -> int:
        total = 0
        for i in range(self.n):
            gi = assign[i]
            for j in self.adj[i]:
                if j > i and assign[j] == gi:
                    total += 1
        return total


# ---------------------------------------------------------------------------
# 로컬 탐색용 상태(증분 집계 — 성능)
# ---------------------------------------------------------------------------


class _MeanVar:
    """조별 '평균값의 모분산'을 **증분**으로 유지한다.

    각 조의 (sum, cnt)로 평균 mean_g = sum/cnt 를 만들고, 데이터가 있는(cnt>0)
    조들의 평균에 대한 모분산을 돌려준다. 집계량 S1=Σmean, S2=Σmean², G=조 수를
    유지해 한 조가 바뀔 때 O(1)로 갱신한다. (gender 는 sum=남자수, cnt=아는 성별수
    → mean=남 비율; att/age 는 값 합/개수.)
    """

    __slots__ = ("sum", "cnt", "scale", "S1", "S2", "G")

    def __init__(self, k: int, scale: float) -> None:
        self.sum = [0.0] * k
        self.cnt = [0] * k
        self.scale = scale
        self.S1 = 0.0
        self.S2 = 0.0
        self.G = 0

    def update(self, g: int, dsum: float, dcnt: int) -> None:
        if dcnt == 0 and dsum == 0.0:
            return
        old_cnt = self.cnt[g]
        if old_cnt > 0:
            old_mean = self.sum[g] / old_cnt
            self.S1 -= old_mean
            self.S2 -= old_mean * old_mean
            self.G -= 1
        self.sum[g] += dsum
        self.cnt[g] += dcnt
        new_cnt = self.cnt[g]
        if new_cnt > 0:
            new_mean = self.sum[g] / new_cnt
            self.S1 += new_mean
            self.S2 += new_mean * new_mean
            self.G += 1

    def term(self) -> float:
        if self.G <= 1:
            return 0.0
        var = self.S2 / self.G - (self.S1 / self.G) ** 2
        if var < 0.0:  # 부동소수 오차 방어
            var = 0.0
        return var / self.scale


class _Searcher:
    """조 배정 상태를 들고, swap 시 집계를 증분 갱신해 비용을 빠르게 평가한다.

    swap 은 조 크기를 보존하므로(한 조가 한 명 잃고 한 명 얻음) **크기 분산항은
    탐색 중 상수**다. 따라서 gender/att/age(평균 분산)와 prev(쌍 수)만 증분 추적하고,
    size 항은 초기 배정에서 한 번 계산해 둔다.
    """

    def __init__(self, problem: _Problem, assign: list[int]) -> None:
        self.p = problem
        self.assign = list(assign)
        k = problem.k
        self.gender = _MeanVar(k, problem.gender_scale)
        self.att = _MeanVar(k, problem.var_att_scale)
        self.age = _MeanVar(k, problem.var_age_scale)
        gsize = [0] * k
        for i, g in enumerate(self.assign):
            gsize[g] += 1
            self._apply(i, g, 1)
        # 크기 분산항(상수)
        self.size_term = _pop_var([float(x) for x in gsize]) / problem.size_scale
        self.prev_together = problem._count_prev_together(self.assign)

    def _apply(self, i: int, g: int, s: int) -> None:
        """멤버 i 를 조 g 에 넣거나(s=+1) 빼며(s=-1) 평균-분산 집계를 갱신."""
        p = self.p
        gd = p.genders[i]
        if gd is not None:
            self.gender.update(g, (s if gd == "M" else 0.0), s)
        a = p.atts[i]
        if a is not None:
            self.att.update(g, s * a, s)
        ag = p.ages[i]
        if ag is not None:
            self.age.update(g, s * ag, s)

    def cost(self) -> float:
        p = self.p
        w = p.w
        prev_term = self.prev_together / p.prev_scale
        return (
            w["size"] * self.size_term
            + w["gender"] * self.gender.term()
            + w["att"] * self.att.term()
            + w["age"] * self.age.term()
            + w["prev"] * prev_term
        )

    def _remove(self, m: int) -> None:
        g = self.assign[m]
        for j in self.p.adj[m]:
            if self.assign[j] == g:
                self.prev_together -= 1
        self._apply(m, g, -1)
        self.assign[m] = -1

    def _add(self, m: int, g: int) -> None:
        for j in self.p.adj[m]:
            if self.assign[j] == g:
                self.prev_together += 1
        self._apply(m, g, 1)
        self.assign[m] = g

    def swap(self, a: int, b: int) -> None:
        ga = self.assign[a]
        gb = self.assign[b]
        if ga == gb:
            return
        self._remove(a)
        self._remove(b)
        self._add(a, gb)
        self._add(b, ga)

    def local_search(self, max_passes: int) -> float:
        cur = self.cost()
        improved = True
        passes = 0
        while improved and passes < max_passes:
            improved = False
            passes += 1
            for a in range(self.p.n):
                ga = self.assign[a]
                for b in range(a + 1, self.p.n):
                    if self.assign[b] == ga:
                        continue
                    self.swap(a, b)
                    new = self.cost()
                    if new < cur - 1e-12:
                        cur = new
                        improved = True
                        ga = self.assign[a]  # a 의 조가 바뀌었으니 갱신
                    else:
                        self.swap(a, b)  # 되돌리기(swap 은 자기역원)
        return cur


# ---------------------------------------------------------------------------
# 후보 생성
# ---------------------------------------------------------------------------


def _adaptive_restarts(n: int) -> int:
    """입력 규모에 따른 기본 재시작 수. 작은 실사용 규모(수십 명)는 넉넉히,
    수백 명은 수 초 내로 끝나도록 축소(§3.6 '반복 횟수 축소' 허용 범위)."""
    if n <= 80:
        return 8
    if n <= 160:
        return 4
    return 2


def _initial_assignment(n: int, k: int, rng: random.Random) -> list[int]:
    """무작위 **균등** 분배(조 크기 차이 ≤ 1)."""
    idx = list(range(n))
    rng.shuffle(idx)
    assign = [0] * n
    for pos, i in enumerate(idx):
        assign[i] = pos % k
    return assign


def _group_stats(problem: _Problem, assign: list[int], g: int) -> dict:
    """조 g 의 통계: 인원, 성비(남/여/미상), 평균 출석률, 평균 나이."""
    idxs = [i for i in range(problem.n) if assign[i] == g]
    male = sum(1 for i in idxs if problem.genders[i] == "M")
    female = sum(1 for i in idxs if problem.genders[i] == "F")
    unknown = sum(1 for i in idxs if problem.genders[i] is None)
    atts = [problem.atts[i] for i in idxs if problem.atts[i] is not None]
    ages = [problem.ages[i] for i in idxs if problem.ages[i] is not None]
    return {
        "group_no": g + 1,
        "size": len(idxs),
        "male": male,
        "female": female,
        "gender_unknown": unknown,
        "avg_attendance": round(sum(atts) / len(atts), 4) if atts else None,
        "avg_age": round(sum(ages) / len(ages), 2) if ages else None,
    }


# ---------------------------------------------------------------------------
# 공개 함수
# ---------------------------------------------------------------------------


def score_assignment(
    members: list[dict],
    assignment: Iterable[int],
    k: int,
    *,
    weights: dict | None = None,
    prev_pairs: Iterable | None = None,
) -> dict:
    """주어진 배정(0-기반 조 인덱스 리스트)의 비용·항별 값을 돌려준다.

    주로 테스트/검증용(무작위 배정 대비 비교 등)과 재계산에 쓴다.
    """
    pairs = build_prev_pairs(members) if prev_pairs is None else _normalize_prev_pairs(prev_pairs)
    problem = _Problem(members, k, weights, pairs)
    assign = list(assignment)
    if len(assign) != problem.n:
        raise ValueError("배정 길이가 멤버 수와 다릅니다.")
    if any(not (0 <= g < k) for g in assign):
        raise ValueError("배정에 범위를 벗어난 조 번호가 있습니다.")
    cost, breakdown, prev_together = problem.score(assign)
    return {
        "cost": cost,
        "cost_breakdown": breakdown,
        "prev_pairs_together": prev_together,
        "prev_pairs_total": problem.num_prev_pairs,
    }


def assign_groups(
    members: list[dict],
    k: int,
    *,
    weights: dict | None = None,
    prev_pairs: Iterable | None = None,
    restarts: int | None = None,
    max_swap_passes: int = 12,
    seed: int | None = None,
) -> dict:
    """멤버 리스트를 k개 조로 균형 배정한다(random-restart + swap 로컬탐색).

    Parameters
    ----------
    members : list[dict]
        M1 `parse_and_merge` 출력 레코드. 키: name, gender, age, birth_year,
        attendance_rate, prev_group.
    k : int
        조 개수(1 ≤ k ≤ 인원수).
    weights : dict, optional
        비용 가중치 override. 키: size/gender/att/age/prev. 기본 `DEFAULT_WEIGHTS`.
    prev_pairs : iterable of (name, name), optional
        '작년 같은 조' 쌍 집합 P. None이면 멤버의 `prev_group`에서 자동 구성.
        (나중에 직전 groupings에서 구성해 넘길 수 있도록 인자로 노출.)
    restarts : int, optional
        무작위 후보(재시작) 수. 많을수록 품질↑/시간↑. None(기본)이면 인원수에
        따라 자동(수십 명=8 … 수백 명=2)으로 정해 수 초 내로 끝나게 한다.
    max_swap_passes : int
        각 후보에서 swap 로컬탐색 최대 패스 수(기본 12, 보통 조기 수렴).
    seed : int, optional
        난수 시드. 고정 시 **결과 재현 가능**.

    Returns
    -------
    dict
        {
          "groups": [[record, ...], ...],   # k개 조. 각 조는 입력 레코드의 리스트
          "assignment": [group_no, ...],    # 입력 멤버 순서에 정렬된 1-기반 조 번호
          "stats": [ {group_no, size, male, female, gender_unknown,
                      avg_attendance, avg_age}, ... ],   # 조별 통계
          "cost": float,                    # 총 비용(낮을수록 균형 좋음)
          "cost_breakdown": {size,gender,att,age,prev: float},  # 정규화 항별 값
          "weights": {...},                 # 실제 적용된 가중치
          "num_groups": k,
          "prev_pairs_total": int,          # P의 쌍 수(|P|)
          "prev_pairs_together": int,       # 그중 '지금도 같은 조'인 쌍 수
          "seed": seed,
        }
    """
    n = len(members)
    if n == 0:
        raise ValueError("멤버가 없습니다.")
    if not isinstance(k, int) or k < 1:
        raise ValueError("조 개수(k)는 1 이상의 정수여야 합니다.")
    if k > n:
        raise ValueError(f"조 개수({k})가 인원수({n})보다 많을 수 없습니다.")

    pairs = build_prev_pairs(members) if prev_pairs is None else _normalize_prev_pairs(prev_pairs)
    problem = _Problem(members, k, weights, pairs)
    rng = random.Random(seed)

    n_restarts = _adaptive_restarts(n) if restarts is None else max(1, restarts)
    best_assign: list[int] | None = None
    best_cost = math.inf
    for _ in range(n_restarts):
        init = _initial_assignment(n, k, rng)
        searcher = _Searcher(problem, init)
        c = searcher.local_search(max_swap_passes)
        if c < best_cost:
            best_cost = c
            best_assign = list(searcher.assign)

    assert best_assign is not None  # restarts>=1 이므로 항상 설정됨
    cost, breakdown, prev_together = problem.score(best_assign)

    groups: list[list[dict]] = [[] for _ in range(k)]
    for i, g in enumerate(best_assign):
        groups[g].append(members[i])
    stats = [_group_stats(problem, best_assign, g) for g in range(k)]

    return {
        "groups": groups,
        "assignment": [g + 1 for g in best_assign],
        "stats": stats,
        "cost": cost,
        "cost_breakdown": breakdown,
        "weights": dict(problem.w),
        "num_groups": k,
        "prev_pairs_total": problem.num_prev_pairs,
        "prev_pairs_together": prev_together,
        "seed": seed,
    }
