# M3 DB 계층 핸드오프

- 날짜 / 세션: 2026-12-18 / M3 (선행: M0, M1, M2)

## 완료한 것
- **스키마 SQL 3종**: `DB/schema.sql`(테이블 3종 + `members.prev_group` 추가, `pgcrypto`),
  `DB/docker-compose.yml`(로컬 Postgres 16), `DB/policies_supabase.sql`(RLS 초안, **M6에서만 적용**).
- **`back/db.py`**: SQLAlchemy 2.0 ORM 모델 + 엔진/세션 + **소유자 범위 CRUD/리포지토리**.
  물리 정본은 `schema.sql`(Postgres), ORM 타입은 **이식 가능**하게 선언해 로컬·Supabase Postgres
  와 **테스트용 in-memory SQLite** 에서 동일 코드가 동작.
- **`back/tests/test_db.py`**: SQLite 로 **소유자 격리/왕복/P 재구성** 실제 검증 + `DATABASE_URL` 있을 때만 도는 **실 Postgres 왕복 테스트**(없으면 skip).
- **테스트 결과**: `pytest -q` → **39 passed, 1 skipped**(M1 16 + M2 16 + **M3 7** + live-PG 1 skip).

## 주요 결정·변경 (PRD/TECH_SPEC와 달라진 점)
- **`members.prev_group text` 컬럼 추가**(M2 권고 반영). 작년 조 영속화 → 엔진 1차 시드.
- **`members`에 `unique(owner_id, name)` 제약 추가**(§2.6 원본엔 없음). 재업로드 **upsert 키**이자 소유자별 이름 유일성 보장(동명이인은 PRD §1.10 한계 그대로).
- **`grouping_assignments.owner_id` 를 중복 보유**(원본 DDL에 이미 있음)하여 조인 없이 소유자 범위 쿼리 가능.
- **ORM 타입 이식 전략**: `Uuid`(PG=native/SQLite=char), `JSON().with_variant(JSONB,"postgresql")`,
  `DateTime(timezone=True)`+파이썬 default, `numeric`↔ORM `Float`(읽기 시 float 코어싱). UUID/타임스탬프 기본값은 **파이썬측**(`uuid.uuid4`, `datetime.now(utc)`)으로 둬 두 DB 동일 동작. (`schema.sql`은 `gen_random_uuid()`/`now()` 사용 — 둘 다 OK.)
- **`.env` 로더 자체 구현**(`load_dotenv`): `python-dotenv` 의존성 추가 없이 루트 `.env` 파싱. `requirements.txt` 불변.
- **환경 제약(머신 고유)**: 이 PC의 애플리케이션 제어 정책이 SQLAlchemy/psycopg **컴파일 DLL 로딩을 차단**. SQLAlchemy는 `.pyd`→순수파이썬 폴백으로 우회(아래). **psycopg(실 Postgres)는 미해결** → 라이브 Postgres 검증 대기. 상세·조치: 공유노트 `ENV_sqlalchemy_psycopg_dll_block.md`.

## 추가·수정된 파일 & 공개 인터페이스

### 파일
- `DB/schema.sql`, `DB/docker-compose.yml`, `DB/policies_supabase.sql`
- `back/db.py` (신규), `back/tests/test_db.py` (신규)

### `back/db.py` 공개 인터페이스
**모델**: `Member`, `Grouping`, `GroupingAssignment`, `Base`
- `Member.to_record() -> dict` : M1/M2 입력 키(`name, gender, age, birth_year, attendance_rate, prev_group`).

**엔진/세션** (`DATABASE_URL` 형식: `postgresql+psycopg://user:pass@localhost:5432/groupingdb`)
- `load_dotenv(path=None, *, override=False) -> dict` — 루트 `.env` → os.environ.
- `get_database_url(url=None) -> str` — 인자 > 환경변수, 없으면 명확한 예외(값은 로그/예외에 미노출).
- `make_engine(url=None, *, echo=False, **kw) -> Engine` — 테스트는 sqlite URL 직접 전달 가능.
- `get_engine()`, `get_sessionmaker()`, `reset_engine()` — 프로세스 공용(lazy).
- `session_scope(factory=None)` — contextmanager(commit/rollback/close).
- **`get_db() -> Iterator[Session]`** — ★M5 FastAPI 의존성(`db: Session = Depends(get_db)`).
- `init_schema(engine=None)` — ORM로 테이블 생성(테스트/부트스트랩용. 운영 Postgres는 `schema.sql` 권장).

**리포지토리 — 전부 첫 인자 뒤 `owner_id` 필수, `where owner_id=:owner_id` 강제**
- `upsert_members(session, owner_id, records) -> list[Member]`
  - records 키: `name`(필수)·`gender`·`age`·`birth_year`·`attendance_rate`·`prev_group`. (owner_id,name) upsert.
- `list_members(session, owner_id, *, active_only=True) -> list[Member]` (이름 정렬)
- `members_to_records(members) -> list[dict]` — Member→M1/M2 레코드(순서 보존).
- `save_grouping(session, owner_id, result, members) -> Grouping`
  - `result`=M2 `assign_groups` 출력. `members`=그 입력에 쓴 **동일 순서 Member 리스트**.
  - 저장: `score<-cost`, `params<-{weights,seed,cost_breakdown}(jsonb)`, `group_no<-assignment[i]`.
  - 길이 불일치/타 소유자 멤버 혼입 → `ValueError`.
- `get_latest_grouping(session, owner_id) -> Grouping|None`
- `get_grouping(session, owner_id, grouping_id) -> Grouping|None` (타 소유자면 None)
- `list_groupings(session, owner_id) -> list[Grouping]` (최신순)
- `list_assignments(session, owner_id, grouping_id) -> list[GroupingAssignment]`
- **`build_prev_pairs_from_db(session, owner_id, grouping_id=None) -> set[frozenset]`**
  - 직전(또는 지정) 편성의 '같은 조 이름 쌍 집합 P'. **`assign_groups(..., prev_pairs=P)` 에 그대로 전달 가능**. 이력 없으면 `set()`.

## 테스트 방법과 결과
- 실행(루트): `.\.venv\Scripts\python.exe -m pytest -q` → **39 passed, 1 skipped** ✅
- **소유자 격리**(핵심): 가짜 owner A·B 각각 저장 → `list_members(A)`·`list_groupings(A)`·`list_assignments(A,gid)` 에 **B 데이터 0**, `get_grouping(B, A의 gid)=None`. 타 소유자 멤버로 `save_grouping` 시도 → `ValueError`.
- **왕복**: M1형 레코드 저장→조회→키/값 보존. upsert 재업로드 시 **중복 생성 없이 갱신**.
- **M2 출력 저장**: `assign_groups` 결과 저장 후 `group_no`가 `result["assignment"]` 와 일치, `score`/`params(weights,seed,cost_breakdown)` 보존.
- **P 재구성**: 저장된 편성에서 `build_prev_pairs_from_db` 가 조별 쌍 수 합과 일치하는 P 생성 → 다음 `assign_groups(prev_pairs=P)` 호출이 `prev_pairs_total==|P|` 로 수용.
- **라이브 Postgres**: `test_live_postgres_roundtrip` 은 `DATABASE_URL` 설정 시만 실행(현재 skip). **라이브 DB 검증 대기**(사유: 이 PC의 DLL 차단으로 psycopg 미동작 — 공유노트 참조).

### 로컬 Postgres 기동법 (DLL 차단 해소된 환경에서)
```powershell
docker compose -f DB/docker-compose.yml up -d
# 스키마 적용 (택1)
docker compose -f DB/docker-compose.yml exec -T db psql -U dev -d groupingdb < DB/schema.sql
#   또는: psql "postgresql://dev:devpass@localhost:5432/groupingdb" -f DB/schema.sql
# .env: DATABASE_URL=postgresql+psycopg://dev:devpass@localhost:5432/groupingdb
.\.venv\Scripts\python.exe -m pytest -q   # live 테스트까지 실행됨
```

## 다음 모듈이 알아야 할 것 (입출력 계약)
- **M4(인증)**: `get_current_user` 가 돌려줄 Supabase user UUID = 그대로 `owner_id`(문자열/UUID 모두 수용, 내부에서 `uuid.UUID` 변환). DB 계층은 인증을 모름 — owner_id만 받는다.
- **M5(웹)**: 표준 흐름
  ```python
  from back.db import get_db, list_members, members_to_records, save_grouping, build_prev_pairs_from_db, upsert_members
  # 업로드: records = parse_and_merge(...); upsert_members(db, owner_id, records)
  members = list_members(db, owner_id)
  records = members_to_records(members)
  P = build_prev_pairs_from_db(db, owner_id)              # 직전 편성 쌍(없으면 set())
  result = assign_groups(records, k, prev_pairs=P, seed=...)
  grouping = save_grouping(db, owner_id, result, members) # 동일 순서 members 전달!
  # 결과 화면: result["groups"]/["stats"], 또는 list_assignments(db, owner_id, grouping.id)
  ```
  - `get_db` 의존성이 요청 끝에 commit/rollback 처리. `save_grouping` 등은 세션만 받고 commit은 의존성/`session_scope`가 담당.
  - 조 개수 검증은 엔진 `ValueError`(k<1·k>인원·빈 멤버)를 잡아 FR-5 안내로 변환.
  - **1차 시드**: 멤버에 `prev_group`(작년 조)만 있고 편성 이력이 없으면 `build_prev_pairs_from_db`는 `set()` → 이 경우 `assign_groups`는 `records`의 `prev_group`에서 P를 **자동 구성**(M2). 즉 첫 편성도 작년 조 중복 최소화가 반영됨.
- **M6(배포/이식)**: Supabase에 `DB/schema.sql` → `DB/policies_supabase.sql`(RLS) 순서로 적용(MCP 우선). Render env `DATABASE_URL`만 Supabase 문자열로 교체. **로컬엔 RLS 미적용**(앱레벨 owner 필터만).

## 미해결 / 주의 / TODO
- [ ] **라이브 Postgres 검증 대기**: 이 PC의 앱 제어 정책이 `psycopg_binary` libpq DLL 차단. 해소(정책 허용/시스템 libpq 설치/타 환경) 후 `test_live_postgres_roundtrip` 통과 확인. (공유노트 `ENV_sqlalchemy_psycopg_dll_block.md`)
- [ ] **venv 조치 재적용 주의**: SQLAlchemy `_*_cy.*.pyd` 8개를 `.pyd.blocked`로 비활성화해 순수파이썬 폴백 사용 중. `pip` 재설치 시 복원되면 재적용 필요. (M5 uvicorn 기동도 이 조치 필요 — 이미 적용됨.)
- [ ] `init_schema`(ORM create_all)와 `schema.sql`은 같은 구조를 반영하지만 **정본은 `schema.sql`**. 스키마 변경 시 둘 다 갱신(또는 `schema.sql`만 쓰고 create_all 지양).
- [ ] `grade`·`active`는 M1이 안 채움 → DB 기본값(`active=true`, `grade=null`). upsert는 이 둘을 건드리지 않음.
- [ ] git 커밋은 M6에서. M3는 커밋하지 않음.
