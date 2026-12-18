# M0 스캐폴드 + 더미데이터 스키마 확정 핸드오프

- 날짜 / 세션: 2026-12-18 / M0 (최초 모듈, 선행 핸드오프 없음)

## 완료한 것
- 폴더 스캐폴드 생성: `front/templates/`, `front/static/`, `back/`, `back/routes/`, `DB/`(+`DB/sample_data/` 기존).
  - 빈 폴더 유지용 `.gitkeep`(front/templates, front/static), 패키지용 `back/__init__.py`, `back/routes/__init__.py`.
- `requirements.txt` 작성(아래 "설치된 버전" 참고).
- `.env.example` 작성(`docs/2_TECH_SPEC.md` §2.12 기준 7개 키).
- `.gitignore` — **이미 존재**(`.env`, `.env.*`, `.mcp.json`, `.venv/`, `__pycache__/`, `uploads/`, `*.xlsx/*.csv` 등). M0 요구사항을 모두 충족하여 추가 변경 없음.
- `back/main.py` — FastAPI 앱 생성 + `GET /healthz`(200) + `front/static` StaticFiles 마운트 + `front/templates` Jinja2Templates 연결(경로만 준비).
- Python venv(`.venv`) 생성 + requirements 설치 완료.
- **더미데이터 2종 실제 컬럼/타입/행수 파악 및 이름키 병합 검증 완료**(아래 "확정 스키마").

## 주요 결정·변경 (PRD/TECH_SPEC와 달라진 점)
- **더미 파일명 = 영문**: `DB/sample_data/members_sample.xlsx`, `DB/sample_data/attendance_sample.xlsx` (문서 예시명과 동일). 한글 파일명이 아니므로 파서는 영문 고정명 또는 디렉터리 스캔으로 접근.
- **`members`에 `기존조` 컬럼이 존재** → PRD §2.10의 "이전 조원 중복 최소화(이전 쌍 집합 P)"를 **첫 편성부터** 더미로 테스트 가능. (TECH_SPEC은 P를 "직전 groupings"에서 구성한다고 했는데, 더미에는 `기존조`가 내장되어 있어 M2 테스트 시드로 활용 가능. DB 스키마의 members에는 `기존조`에 해당하는 컬럼이 없으므로 M1/M3에서 처리 방침 결정 필요 — "미해결" 참고.)
- **출석부는 단순 "이름+출석횟수"가 아니라 분기별 멀티헤더 시트** 구조(아래). M1 파싱이 이 구조를 전용 처리해야 함.
- `requirements.txt`는 `python-jose[cryptography]`로 명시(TECH_SPEC의 `python-jose` 대비 암호화 extra 포함).

## 추가·수정된 파일 & 공개 인터페이스
- `back/main.py`
  - `app = FastAPI(title="청년부 조편성 보조 웹앱", version="0.1.0")`
  - `BASE_DIR = Path(__file__).resolve().parent.parent` (프로젝트 루트), `TEMPLATES_DIR=front/templates`, `STATIC_DIR=front/static`
  - `/static` → StaticFiles(front/static), `templates` = Jinja2Templates(front/templates)
  - `GET /healthz` → `JSONResponse({"status": "ok"})` (200)
- `requirements.txt`, `.env.example`, `back/__init__.py`, `back/routes/__init__.py`, `front/templates/.gitkeep`, `front/static/.gitkeep`
- 실행 커맨드: 프로젝트 루트에서 `uvicorn back.main:app --reload` (venv 활성화 후). 테스트 시 `.\.venv\Scripts\python.exe -m uvicorn back.main:app --port 8000`.

### 설치된 버전 (pip freeze, 핵심)
```
fastapi==0.168.3        uvicorn==0.58.0        Jinja2==3.1.6
python-multipart==0.0.36 pandas==3.1.2         openpyxl==3.1.5
httpx==0.29.0           python-jose==3.5.0     SQLAlchemy==2.1.10
psycopg==3.3.10         pytest==9.2.0
```

## 확정 데이터 스키마 (★ M1 파싱의 입력 계약)

### 1) 인적사항 — `DB/sample_data/members_sample.xlsx`
- 시트 1개: **`성별_나이_양식`**, **44행 × 4열**, 헤더 1행(정상).
- 컬럼(순서 고정):

  | 컬럼명 | 타입 | 값 예시 / 의미 |
  |--------|------|----------------|
  | `기존조` | str | `'1조'`,`'2조'`,`'3조'`,`'4조'` — **작년(이전) 조**. 분포 1조10·2조11·3조12·4조11 |
  | `이름` | str | `'김도윤'` — **병합 키**. 44명 모두 고유(동명이인 없음) |
  | `성별` | str | `'남'` / `'여'` (각 22명). → DB `gender`는 `'M'/'F'`이므로 **M1에서 남→M, 여→F 매핑** |
  | `나이_또는_출생연도` | int64 | `27`~`40` 범위 → 값이 작으므로 **나이로 해석**(출생연도 아님). DB `age`에 저장, `birth_year`는 null 가능 |

- 나이가 2000 이상이면 출생연도, 아니면 나이로 분기 처리 권장(컬럼명이 "나이_또는_출생연도"이므로).

### 2) 출석부 — `DB/sample_data/attendance_sample.xlsx`
- **시트 4개**: `14분기(1-3월)`, `24분기(4-6월)`, `34분기(7-9월)`, `44분기(10-12월)`.
- 각 시트 구조(멀티헤더, `header=None`으로 읽어 수동 처리):
  - **행0**: 날짜(주일 1회/4열마다 1개, 나머지 병합 빈칸). Q1~Q3은 `datetime`, **Q4는 문자열**(`'10/4'`,`'11/1'`…).
  - **행1**: 모임종류 서브라벨 `주일예배`,`오후모임`,`청년모임`,`조별모임` (매 주차 4열 반복).
  - **행2~**: 데이터. **열0 = 조(`'1조'`…)**, **열1 = 이름(병합 키)**, 열2~ = 출석여부 **bool(True/False)**.
  - 열 수 54 = 2(조·이름) + 13주 × 4모임.
- **분기별 명단이 다름**(43/41/41/39명) — 중도 합류/이탈 반영. **4분기 합집합 = 44명**.
- **이름 병합 검증 결과**: members(44) ∩ attendance(44) = **44, 양쪽 모두 누락 0, 동명이인 0 → 이름 키 병합 OK**.

### 3) 출석률 산출 (M1/M2 결정 필요)
- 셀=bool. 두 가지 분모 선택지(둘 다 더미로 계산됨):
  - **(A) 전체 모임 기준**: 4모임 전부 포함. 예) 서연우 0.42, 조지호 0.17, 전수빈 0.03.
  - **(B) 주일예배만**: 각 주차 첫 열(열 2,6,10,…)만. 예) 서연우 0.77, 조지호 0.29, 전수빈 0.08.
- **권장: (B) 주일예배 기준**(핵심 출석 지표, 0~1 범위 명확). 단 **분기별 명단이 달라 분모(참여 가능 주차)가 사람마다 다를 수 있음** → 해당 인물이 등장한 시트/주차만 분모에 넣는 방식 권장. 최종 선택은 M1에서 확정하고 M2 가중치와 함께 문서화.

## 테스트 방법과 결과
- **앱 기동/헬스체크**:
  ```powershell
  .\.venv\Scripts\python.exe -m uvicorn back.main:app --port 8000
  curl http://localhost:8000/healthz
  ```
  → **HTTP 200, `{"status":"ok"}`** ✅
- **더미 로드/스키마**: `pandas`로 2종 파일 열어 컬럼·타입·행수 출력 + 이름 병합 검증 → **44∩44=44 병합 OK** ✅
  - (검사 스크립트는 스크래치패드에 있었고 저장소에 커밋하지 않음. 재현은 위 "확정 스키마"로 충분.)

## 다음 모듈이 알아야 할 것 (입출력 계약)
- **M1(파싱)**:
  - 입력: 위 2개 파일(.xlsx). members는 단순 1시트, attendance는 **4시트·멀티헤더·bool** 전용 파서 필요.
  - 출력(제안): 멤버 레코드 `list[dict]` — 최소 키 `name, gender('M'/'F'), age, attendance_rate(0~1), prev_group(기존조, 선택)`.
  - 병합 키 = `이름`(공백 strip). 성별 매핑 남→M/여→F. 나이 2000↑이면 birth_year.
  - 엣지: 분기별 명단 상이, Q4 날짜 문자열, 빈 셀/행0·행1(라벨)·조 머리행 제외.
- **M2(엔진)**: `기존조`를 "이전 조 쌍 집합 P"로 변환해 중복 최소화 테스트 가능(첫 편성부터 더미로 검증).
- **M3(DB)**: `members` DDL(§2.6)에는 `기존조`/`birth_year`/`age` 컬럼이 있음. `기존조`는 DDL에 없으므로 저장하려면 컬럼 추가 or 최초 groupings로 적재 방침 결정.

## 미해결 / 주의 / TODO
- [ ] **`기존조` 저장 전략**: DB members에 컬럼이 없음. (a) `members`에 `prev_group text` 추가, (b) 최초 `groupings`+`grouping_assignments`로 적재해 "이전 조"로 사용, (c) M2 테스트 시드로만 사용. → M2/M3에서 결정.
- [ ] **출석률 분모 정의**((A) 전체 vs (B) 주일예배, 분기별 명단 상이 처리) → M1에서 확정.
- [ ] 출석부 Q4 날짜가 문자열이라 날짜 파싱이 필요하면 포맷 분기(`datetime` vs `'MM/DD'`) 처리.
- [ ] 더미 xlsx는 `.gitignore`의 `*.xlsx`로 git 추적 제외됨(개인정보 아님이나 규칙상 미커밋). 다음 세션도 로컬 파일 사용.
- [ ] M1·M2는 M0에 병렬 의존(서로 독립). 한 세션 1모듈 규칙(§3.1) 유지.
