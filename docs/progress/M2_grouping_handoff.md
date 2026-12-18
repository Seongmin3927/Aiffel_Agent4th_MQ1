# M2 조편성 엔진 핸드오프

- 날짜 / 세션: 2026-12-18 / M2 (선행: M0, M1)

## 완료한 것
- `back/grouping.py` 작성 — M1 `parse_and_merge` 출력 레코드 리스트 → **성비·출석률·나이 균형 + 이전 조원 중복 최소화** 조 배정. **순수 함수**(DB·웹·인증 의존 없음, 로그에 개인정보/원본값 미출력).
- 비용 함수(정규화 후 가중합) + **random-restart + swap 로컬탐색** 휴리스틱(TECH_SPEC §2.10).
- `prev_group`(기존조)에서 "이전 쌍 집합 P" 자동 구성 + **명시적 P 인자**도 수용. P가 없으면 `w_prev` 자동 0.
- **None 방어**(gender/age/attendance_rate 결측)로 크래시 없음.
- **seed 재현성** + 성능 최적화(증분 분산 추적). `back/tests/test_grouping.py` — pytest **16개 전부 통과**(M1 16 + M2 16 = 총 32 통과).

## 주요 결정·변경 (PRD/TECH_SPEC와 달라진 점)
- **비용항 정규화 방식**(TECH_SPEC §2.10은 "각 항목 정규화"만 명시 → 구체화):
  - `size`  : 조 크기 모분산 ÷ (평균 조크기)². (swap은 크기 보존 → 탐색 중 **상수**.)
  - `gender`: 조별 **남 비율**의 모분산 ÷ `p(1−p)` (p=전체 남 비율). 아는 성별만 분모.
  - `att`   : 조별 평균 출석률의 모분산 ÷ (전체 출석률 모분산).
  - `age`   : 조별 평균 나이의 모분산 ÷ (전체 나이 모분산).
  - `prev`  : (지금도 같은 조인 이전 쌍 수) ÷ |P|.
  - 각 항 분모에 `_EPS=1e-9`. 전부 대략 [0,1] 스케일이라 가중치가 서로 비교 가능. 분모가 0(모두 동일 값/한 성별 등)이면 해당 항 0.
- **기본 가중치**(`DEFAULT_WEIGHTS`): size=gender=att=age=prev=**1.0**. `weights={...}`로 항별 override, 알 수 없는 키는 무시.
- **성능/기본 반복수**(§3.6 "반복 횟수 축소" 허용): `restarts=None`(기본)이면 인원수에 따라 자동 (≤80→8, ≤160→4, 그 외→2), `max_swap_passes=12`(보통 조기 수렴). 실측: n=44 0.2s, n=120 0.9s, n=200 4.8s, n=300 4.1s (모두 "수 초" 충족, PRD §C). 품질은 반복 수 증가에도 동일(구조적 데이터에서 1회 재시작도 수렴).
- **출력에 `assignment` 추가**: 입력 멤버 순서에 정렬된 **1-기반 조 번호** 리스트 → M3가 `grouping_assignments.group_no`로 바로 저장 가능.

## 추가·수정된 파일 & 공개 인터페이스
- `back/grouping.py`
  - `DEFAULT_WEIGHTS = {"size":1.0,"gender":1.0,"att":1.0,"age":1.0,"prev":1.0}`
  - **`assign_groups(members, k, *, weights=None, prev_pairs=None, restarts=None, max_swap_passes=12, seed=None) -> dict`**
    - 입력 `members`: M1 레코드 키 `name, gender('M'/'F'/None), age(int|None), birth_year(int|None), attendance_rate(float 0~1), prev_group(str|None)`.
    - `prev_pairs`: `(name, name)` 쌍들의 iterable(옵션). None이면 `prev_group`에서 구성.
    - 반환 구조(★M3/M5 입력 계약):
      ```python
      {
        "groups": [[record, ...], ...],   # k개 조. 각 조는 입력 레코드(dict) 리스트
        "assignment": [group_no, ...],    # 입력 멤버 순서, 1-기반 조 번호
        "stats": [ {group_no, size, male, female, gender_unknown,
                    avg_attendance, avg_age}, ... ],
        "cost": float,                    # 총 비용(낮을수록 균형 좋음)
        "cost_breakdown": {"size","gender","att","age","prev": float},
        "weights": {...},                 # 실제 적용된 가중치(prev 자동 0 반영)
        "num_groups": k,
        "prev_pairs_total": int,          # |P|
        "prev_pairs_together": int,       # 그중 '지금도 같은 조'인 쌍 수
        "seed": seed,
      }
      ```
    - 검증: `k<1`·`k>len(members)`·빈 멤버 → `ValueError`(명확한 메시지). (M5가 FR-5/G-3 사용자 안내로 변환.)
  - **`build_prev_pairs(members) -> set[frozenset]`**: `prev_group` 같은 값끼리 이름 쌍 집합.
  - **`score_assignment(members, assignment, k, *, weights=None, prev_pairs=None) -> dict`**: 주어진 0-기반 배정의 `cost`·`cost_breakdown`·`prev_pairs_together/total`. (검증·무작위 대비 비교·재계산용.)
  - 내부(비공개): `_Problem`(정규화 상수+전체 재계산 `score`), `_Searcher`+`_MeanVar`(증분 분산으로 swap 평가 O(1)), `_initial_assignment`(무작위 **균등** 분배), `_group_stats`, `_adaptive_restarts`.
- `back/tests/test_grouping.py` (신규, 16 테스트)

### 통계 산출식 (`stats[i]`, 조별)
- `size` = 조 인원 수.
- `male`/`female`/`gender_unknown` = gender가 'M'/'F'/None 인 인원 수(합=size).
- `avg_attendance` = 그 조에서 **attendance_rate가 있는** 멤버들의 평균(소수 4자리), 없으면 `None`.
- `avg_age` = 그 조에서 **age가 있는** 멤버들의 평균(소수 2자리), 없으면 `None`.

## 테스트 방법과 결과
- 실행(루트): `.\.venv\Scripts\python.exe -m pytest -q` → **32 passed**(M1 16 + M2 16) ✅
- M2 검증 커버리지(WORK_UNITS M2 "독립 테스트"):
  - (1) 조 크기 균등: `max-min ≤ 1` (40명/4조, 41명/4조 모두).
  - (2) gender/att/age 각 지표만 가중 시 편차가 **무작위 평균 대비 감소**(≤60%); 기본 가중치 총비용은 무작위 30개 후보 최소보다 **작거나 같음**.
  - (3) `prev` 가중 시 '같은 조 이전 쌍 수'가 **무시(w_prev=0)했을 때보다 감소**; `build_prev_pairs`(4조×C(10,2)=180쌍) + 명시적 P 경로.
  - (4) 같은 seed → `assignment`·`cost` **동일**. 다른 seed도 유효 배정(전원·균등).
  - None 방어: 성별/나이/출석률 결측·전부 None → 크래시 없음, 통계 `None` 그레이스풀, `prev_group` 전부 None → `w_prev=0`.
  - k 검증(0·음수·초과·빈 멤버 → `ValueError`), k=1 동작.
  - 더미 경로(있을 때만): `parse_and_merge(DB/sample_data/*.xlsx)` → 44명 → 6조, 크기 균등·통계·재현성.

## 다음 모듈이 알아야 할 것 (입출력 계약, 가정)
- **M3(DB) — `prev_group` 저장 전략 권고(M0/M1 이월 이슈 결론)**:
  - **권장: `members` DDL(§2.6)에 `prev_group text` 컬럼 추가**로 영속화. 엔진은 이 값을 **시드**로 써서 첫 편성부터 중복 최소화 가능(더미 `기존조`도 이 경로로 흐름).
  - 이후 편성에서는 **직전 `groupings`/`grouping_assignments`에서 쌍 집합 P를 구성**해 `assign_groups(..., prev_pairs=P)`로 넘기는 것이 더 정확(여러 해 누적도 확장 가능). 즉 **1차 시드=`members.prev_group`, 이후=직전 배정에서 P 구성** 병행.
  - 저장 시 M2 출력의 `assignment`(1-기반 group_no, 입력 순서)를 각 `member_id`에 매핑해 `grouping_assignments(group_no)`로, `cost`를 `groupings.score`로, `weights`를 `groupings.params(jsonb)`로 저장 권장.
- **M5(웹)**: `/grouping` POST에서 owner_id 범위로 멤버 로드 → `assign_groups(members, k, seed=…)` → `groups`/`stats` 템플릿 렌더(FR-6/7/8), 결과 DB 저장(FR-9). 조 개수 검증은 엔진 `ValueError`를 잡아 사용자 안내로. 재현이 필요 없으면 seed 생략(매번 다른 초안), 재현 원하면 seed를 `params`에 기록.
- **입력 계약**: 반드시 M1 `parse_and_merge` 키를 그대로 사용. `groups` 안의 레코드는 입력 dict **참조**(복사 아님) — 읽기 전용으로 쓸 것.

## 미해결 / 주의 / TODO
- [ ] 비용 가중치 **기본값(전부 1.0)은 합리적 출발점**. 실제 데이터에서 성비 우선 등 선호가 있으면 M5에서 가중치 UI/프리셋 노출 고려(스코프 밖이면 상수 유지).
- [ ] 아주 큰 로스터(수백 명↑)는 pure-Python O(restarts·passes·n²)라 수 초를 넘을 수 있음 → `restarts`/`max_swap_passes`를 낮춰 호출(§3.6 허용). 실사용 규모(청년부 ~44명)는 0.2s.
- [ ] 동명이인: 입력에서 이름이 겹치면 P 구성·참조가 첫 레코드 기준으로 합쳐짐(PRD §1.10 한계 그대로). M1이 이미 중복 이름을 1건으로 정리.
- [ ] git 커밋은 M6에서. M2는 커밋하지 않음.
