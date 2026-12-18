# M1 파싱 모듈 핸드오프

- 날짜 / 세션: 2026-12-18 / M1 (선행: M0)

## 완료한 것
- `back/parsing.py` 작성 — xlsx/csv 로드 → 필수 컬럼 검증 → **이름 키 병합** → **출석률 산출** → 정규화 레코드(`list[dict]`) 반환. **순수 함수**(DB·웹·인증 의존 없음).
- 입력은 **파일 경로(str/Path) 또는 bytes** 모두 지원. bytes 는 매직바이트로 xlsx/csv 자동 판별.
- `.xlsx`·`.csv` 둘 다 지원(FR-3). 구형 `.xls`(OLE2)는 명확히 거절.
- `back/tests/test_parsing.py` — pytest 16개, **전부 통과**(정상 경로 + 오류 케이스).

## 주요 결정·변경
- **출석률 분모 = 전체 모임(주일예배·오후모임·청년모임·조별모임 4종 전부) 기준** — **사용자 결정(2026-12-18)으로 주일예배 단독 기준에서 변경**. 기본값 `meeting_label=None`.
- **분모는 "그 사람이 명단에 등장(행 보유)한 분기의 (집계 대상) 모임 주차 수 합"**. 분기별 명단이 달라도(43/41/41/39) 사람마다 참여 가능 주차가 달라지는 걸 반영. `possible = Σ(등장 분기의 집계 열 수)`, `present = 그 중 True 수`, `rate = present/possible`(0~1, 데이터 없으면 0.0).
- `meeting_label` 인자로 특정 모임만 집계 가능(예: `'주일예배'`). 라벨행(행1)에서 해당 라벨 열을 **동적 탐지**(위치 하드코딩 아님).
- `나이_또는_출생연도` 분기 임계값은 **1900**(≥1900 → 출생연도로 보고 `age = ref_year - birth_year` 환산, 미만 → 나이). `ref_year` 기본 = 오늘 연도, 테스트는 2026 고정.
- 성별 매핑: 남→`'M'`, 여→`'F'`(남자/여자/영문도 수용). 매핑 실패 시 `None`.
- 컬럼은 별칭 매칭(strip·소문자 무시): 이름/성별/나이·출생연도/기존조. 동명이인은 MVP 한계(PRD §1.10) — 첫 레코드 유지.

## 추가·수정된 파일 & 공개 인터페이스
- `back/parsing.py`
  - 예외: `ParsingError`(베이스) / `UnsupportedFileError` / `MissingColumnError` / `EmptyFileError`
  - `parse_members(source, *, ref_year=None) -> list[dict]`
    - 레코드 키: `name:str, gender:'M'|'F'|None, age:int|None, birth_year:int|None, prev_group:str|None`
  - `parse_attendance(source, *, meeting_label=None) -> dict[name, {'present':int,'possible':int}]`  (기본=전체 모임)
  - `parse_and_merge(members_source, attendance_source, *, meeting_label=None, ref_year=None) -> list[dict]`  (기본=전체 모임)
    - **최종 레코드 키(★M2·M3·M5 입력 계약)**: `name, gender('M'/'F'/None), age(int|None), birth_year(int|None), attendance_rate(float 0.0~1.0), prev_group(str|None)`
  - 상수 `SUNDAY_WORSHIP = '주일예배'`
- `back/tests/__init__.py`, `back/tests/test_parsing.py` (신규)

## 테스트 방법과 결과
- 실행(루트): `.\.venv\Scripts\python.exe -m pytest -q` → **16 passed** ✅
- 정상: 더미 2종 → 44 레코드, 성별 M22/F22, 나이 27~40, `attendance_rate` 전부 0.0~1.0.
  - 회귀 고정값(**전체 모임 기준**, 기본): 서연우 0.42 / 조지호 0.17 / 전수빈 0.03 (M0 전체모임 분석 예시와 일치). (참고: 주일예배만 기준은 0.77/0.29/0.08.)
- 오류: 잘못된 확장자(.pdf)·필수컬럼(성별) 누락·빈 bytes·0바이트 파일·헤더만 있고 행 없음·깨진 xlsx(PK+쓰레기)·없는 경로·구형 .xls → 각각 **전용 예외**.
- bytes 입력 == 경로 입력 동일 결과 검증. CSV 멤버 + 출생연도 환산 단위 검증.

## 다음 모듈이 알아야 할 것 (입출력 계약)
- **M2(엔진)**: `parse_and_merge` 출력(위 키)을 그대로 입력으로 쓰면 됨. `prev_group`(기존조 '1조'~'4조')로 "이전 쌍 집합 P" 구성 가능 → 첫 편성부터 중복 최소화 테스트. `gender`가 `None`·`attendance_rate=0.0`·`age=None`인 멤버가 있을 수 있으니 엔진 비용함수는 None 방어 필요.
- **M3(DB)**: 레코드 키가 `members` DDL(§2.6)과 거의 1:1 — `name, gender, birth_year, age, attendance_rate`. **`prev_group`은 members DDL에 컬럼 없음**(M0 미해결 그대로) → 저장 전략 M3에서 결정(컬럼 추가 or 최초 groupings로 적재). `grade`·`active`는 M1이 채우지 않음(기본값은 DB/서비스에서).
- **M5(웹)**: `/upload` 에서 두 파일 bytes 를 받아 `parse_and_merge(members_bytes, attendance_bytes)` 호출 → 결과를 owner_id 범위로 DB 저장. 파싱 예외 4종을 잡아 FR-5 사용자 안내로 변환(저장 **전** 거부). 어느 파일이 members/attendance 인지는 업로드 폼에서 구분해 전달해야 함(자동판별 안 함).

## 미해결 / 주의 / TODO
- [ ] **어느 파일이 members/attendance 인지 구분**은 호출측(M5 폼) 책임. 파서는 역할 자동판별 안 함.
- [ ] `prev_group` 저장 전략 여전히 미정(M0에서 이월) → M3/M2에서 결정.
- [ ] 출석 셀이 bool 외 표기(O/출석 등)도 `_truthy`로 수용하지만, 더미는 순수 bool. 실제 업로드 포맷이 다르면 `_truthy` 확장.
- [ ] CSV 출석부는 단일 시트로만 지원(멀티분기 불가). 더미는 xlsx 4시트. 실사용 CSV 출석부 요구 시 포맷 합의 필요.
- [ ] git 커밋은 M6에서. M1은 커밋하지 않음.
