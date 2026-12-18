# 3. WORK UNITS — 단위 작업 명세서

> 청년부 조편성 보조 웹앱 (MVP) · 구현 작업 단위(모듈)
> 최종 수정: 2026-12-18 · 관련: [2_TECH_SPEC.md](2_TECH_SPEC.md)

## 3.0 작성 원칙 — 왜 모듈·세션으로 쪼개는가
- 큰 작업을 한 번에 뭉쳐 구현하면 오류가 많다. **작은 모듈로 나눠 순서대로 구현·검증**하면 오류가 준다.
- LLM 작업 시 한 세션에서 너무 길어지면 **컨텍스트 오버플로우/품질 저하** 위험이 크다.
- 따라서 **모듈 1개 = 세션(대화창) 1개**로 작업하고, 모듈이 끝나면 **핸드오프 요약 파일**을 남겨 다음 세션이 그걸 읽고 이어간다.
- **각 모듈은 반드시 구현 후 독립적으로 테스트 가능**해야 한다(의존 대상이 없으면 **목업/더미데이터**로 검증).

## 3.1 세션 작업 규칙 (모든 모듈 공통)
1. **세션 시작 시 읽기 순서**: 루트 `CLAUDE.md` → `docs/`(README·PRD·TECH_SPEC·본 문서·CHECKLIST) → **`docs/progress/`의 최신 핸드오프 파일**.
2. 해당 모듈만 구현한다. 스코프 밖([1_PRD.md](1_PRD.md) 비목표)은 건드리지 않는다.
3. **독립 테스트를 통과**시킨다(아래 각 모듈의 "독립 테스트" 기준).
4. 모듈 종료 시 **핸드오프 파일 작성**: `docs/progress/M<n>_<slug>_handoff.md` (양식 §3.2).
5. [3_WORK_UNITS.md](3_WORK_UNITS.md) 상태표와 [4_FINAL_CHECKLIST.md](4_FINAL_CHECKLIST.md) 해당 항목을 갱신한다.

## 3.2 핸드오프 파일 양식 (`docs/progress/M<n>_<slug>_handoff.md`)
```markdown
# M<n> <모듈명> 핸드오프
- 날짜 / 세션:
## 완료한 것
## 주요 결정·변경 (PRD/TECH_SPEC와 달라진 점 있으면 명시)
## 추가·수정된 파일 & 공개 인터페이스 (함수 시그니처/라우트/스키마)
## 테스트 방법과 결과 (명령어 + 통과 여부)
## 다음 모듈이 알아야 할 것 (입출력 계약, 가정)
## 미해결 / 주의 / TODO
```

## 3.3 모듈 의존 & 순서
```
M0(스캐폴드·스키마 확정)
 ├─► M1(파싱·순수함수)        ┐
 ├─► M2(조편성 엔진·순수함수)  ├─► M5(웹 통합 + 템플릿) ─► M6(배포·이식)
 ├─► M3(DB 계층)              │
 └─► M4(인증)                 ┘
```
> M1·M2는 DB/웹 없이 **가장 먼저 독립 테스트**가 되는 순수 로직이라 앞에 둔다. M5에서 M1~M4를 결합한다.

## 3.4 진행 상태표
| ID | 모듈(세션) | 선행 | 독립 테스트 수단 | ⏱ 목표 | 상태 |
|----|-----------|------|------------------|--------|------|
| M0 | 스캐폴드 + 더미데이터 스키마 확정 | - | 앱 기동·더미 로드 | 20m | ☑ (2026-12-18, 핸드오프: [M0](progress/M0_scaffold_handoff.md)) |
| M1 | 파싱 모듈(xlsx/csv→레코드) | M0 | pytest + 더미데이터 | 35m | ☑ (2026-12-18, 핸드오프: [M1](progress/M1_parsing_handoff.md)) |
| M2 | 조편성 엔진(휴리스틱) | M0 | pytest + 목업 멤버 | 45m | ☑ (2026-12-18, 핸드오프: [M2](progress/M2_grouping_handoff.md)) |
| M3 | DB 계층(로컬 Postgres) | M0 | CRUD 스크립트(가짜 owner_id) | 30m | ☑ (2026-12-18, 핸드오프: [M3](progress/M3_db_handoff.md)) |
| M4 | 인증(Supabase Auth+쿠키) | M0 | 임시 보호 라우트 접근/차단 | 40m | ☑ (2026-12-18, 핸드오프: [M4](progress/M4_auth_handoff.md)) |
| M5 | 웹 통합 + 템플릿 | M1~M4 | 로그인→업로드→편성 E2E(로컬) | 45m | ☑ (2026-12-18, 핸드오프: [M5](progress/M5_web_handoff.md)) |
| M6 | 배포 + Supabase 이식 | M5 | 공개 URL 동작·RLS | 35m | ☑ (2026-12-18, 핸드오프: [M6](progress/M6_deploy_handoff.md)) · 배포: https://aiffel-agent4th-mq1.onrender.com |

---

## M0 — 스캐폴드 + 더미데이터 스키마 확정
- **목표**: 개발 토대 + **실제 데이터 컬럼 구조 확정**(이후 모든 모듈의 기준).
- **작업**: 폴더(`front/`,`back/`,`DB/`) · venv · `requirements.txt`(fastapi, uvicorn, jinja2, python-multipart, pandas, openpyxl, httpx, python-jose, sqlalchemy, psycopg[binary], pytest) · `.gitignore` · `.env.example` · 최소 FastAPI(`back/main.py`, `/healthz`). **`DB/sample_data/`의 업로드된 더미 2종을 열어 실제 컬럼/타입 파악 → 확정 스키마를 핸드오프에 기록**.
- **독립 테스트**: `uvicorn back.main:app` → `/healthz` 200. 더미 파일을 pandas로 읽어 컬럼명·행수 출력.
- **완료 기준**: 앱 기동 + 확정 데이터 스키마 문서화.
- **핸드오프**: `M0_scaffold_handoff.md` — 확정 컬럼/타입, requirements, 폴더 상태.

## M1 — 파싱 모듈 (순수 함수)
- **목표**: 파일 → 정규화된 멤버 레코드(+출석률). **DB·웹 의존 없음**.
- **작업**: `back/parsing.py` — .xlsx/.csv 로드, 필수 컬럼 검증, **이름 키로 인적사항+출석부 병합**, 출석률 산출. 입력은 파일경로/바이트, 출력은 dict 리스트.
- **독립 테스트**: `DB/sample_data/`의 더미 2종을 넣어 **pytest**로 결과·출석률 검증. 잘못된 파일/누락 컬럼 → 명확한 예외.
- **완료 기준**: 더미로 파싱·병합·출석률 통과, 오류 케이스 처리.
- **핸드오프**: `M1_parsing_handoff.md` — 함수 시그니처, 입출력 스키마, 엣지 처리.

## M2 — 조편성 엔진 (순수 함수)
- **목표**: 멤버 리스트 → 균형 + 이전중복 최소화 배정. **DB·웹 의존 없음**.
- **작업**: `back/grouping.py` — 비용 함수(크기·성비·출석률·나이 분산 + 이전쌍 수), random-restart + swap 로컬탐색, 최적 선택. 입력에 이전 쌍집합 `P`(옵션).
- **독립 테스트**: **목업 멤버 데이터**(또는 M1 출력)로 pytest — 조 크기 균등, 성비/출석률/나이 편차 감소, `P` 주면 중복 쌍 수 감소 확인.
- **완료 기준**: 목업으로 재현 가능한 균형 결과 + 비용 반환.
- **핸드오프**: `M2_grouping_handoff.md` — 엔진 API, 가중치 기본값, 통계 산출식.

## M3 — DB 계층 (로컬 Postgres)
- **목표**: 이식 가능한 저장소. **웹·인증 없이 테스트**.
- **작업**: 로컬 Postgres 기동(설치 또는 `DB/docker-compose.yml`) · `DB/schema.sql`(pgcrypto 포함) 적용 · `back/db.py`(SQLAlchemy 엔진/세션, `DATABASE_URL`) · members/groupings/assignments **CRUD 함수(항상 `owner_id` 범위)**.
- **독립 테스트**: **가짜 owner_id**로 insert/select 스크립트 — 소유자 범위 조회가 타 사용자 데이터를 배제하는지 확인. (여유 시 M1 출력 저장도)
- **완료 기준**: 테이블 3종 생성 + 소유자 범위 CRUD 동작.
- **핸드오프**: `M3_db_handoff.md` — 모델/리포 함수, DATABASE_URL 형식.

## M4 — 인증 (Supabase Auth + 쿠키)
- **목표**: 가입/로그인/로그아웃 + 보호. **다른 기능 없이 테스트**.
- **작업**: Supabase 프로젝트(인증용, MCP 우선) · 이메일 확인 OFF · 비밀번호 길이·복잡도 · `back/auth.py`(Auth REST 호출, **httpOnly 쿠키**, **JWT 서명 검증 의존성 `get_current_user`→owner_id**) · **임시 보호 라우트** 하나.
- **독립 테스트**: 가입→로그인 후 임시 보호 라우트 200, 비로그인 시 401/리다이렉트. 쿠키 플래그 확인.
- **완료 기준**: 인증 왕복 + 보호 동작. 비밀번호·토큰 로그 미기록.
- **핸드오프**: `M4_auth_handoff.md` — `get_current_user` 사용법, 쿠키 이름/옵션, owner_id 획득.

## M5 — 웹 통합 + 템플릿
- **목표**: M1~M4를 라우트·화면으로 결합(E2E).
- **작업**: 라우트(`/upload`,`/members`,`/grouping`,`/grouping/{id}`) — 인증 의존성으로 owner_id 획득 → 파서(M1)·엔진(M2)·DB(M3) 호출(모두 소유자 범위). `front/templates`(login, signup, upload, grouping, result) + `front/static` 최소 스타일. 조별 통계 표시.
- **독립 테스트**: 로컬에서 로그인 → **더미 업로드 → 편성 실행 → 결과·통계** 완주. 재실행 시 이전 중복 감소 확인.
- **완료 기준**: 핵심 시나리오([1_PRD.md](1_PRD.md) §1.5) 로컬 통과 + 보안 점검([4_FINAL_CHECKLIST.md](4_FINAL_CHECKLIST.md) §B).
- **핸드오프**: `M5_web_handoff.md` — 라우트 목록, 화면 상태, 남은 것.

## M6 — 배포 + Supabase 이식
- **목표**: 공개 URL 서비스 + 클라우드 DB.
- **작업**: `git init`·커밋(.env 제외) · GitHub push · **Render Web Service(MCP 우선)** · **Supabase에 `DB/schema.sql` + `policies_supabase.sql`(RLS) 적용** · (데이터 있으면) 마이그레이션 · Render env `DATABASE_URL`=Supabase·`APP_ENV=production`·쿠키 `secure=True`.
- **독립 테스트**: 공개 URL에서 가입·로그인·업로드·편성 동작, **Supabase RLS 활성** 확인.
- **완료 기준**: [4_FINAL_CHECKLIST.md](4_FINAL_CHECKLIST.md) §D 통과.
- **핸드오프**: `M6_deploy_handoff.md` — 배포 URL, 이식 결과, 남은 하드닝(§F).

---

## 3.5 더미데이터 위치 (지정)
- **자리**: `DB/sample_data/` (설명·기대 컬럼은 [DB/sample_data/README.md](../DB/sample_data/README.md))
- **올릴 파일 2종**:
  - `DB/sample_data/members_sample.xlsx` — **인적사항**(이름·성별·생년/나이·(선택)학년·연락처)
  - `DB/sample_data/attendance_sample.xlsx` — **출석부**(이름·날짜별 출석 또는 출석 횟수)
- M0에서 이 파일들을 열어 **실제 컬럼으로 스키마를 확정**하고, M1 파싱·M2 엔진 테스트의 입력으로 재사용한다.
- (대안) 한 `.xlsx`에 **시트 2개**(인적사항/출석부)로 올려도 됨 — 이 경우 M0에서 시트 기준으로 처리.

## 3.6 시간이 부족할 때 희생 순서 (스코프 가드)
1. M5 템플릿 스타일 → 최소 HTML.
2. M2 반복 횟수 축소(품질↓ 허용).
3. M6 배포·이식은 로컬 데모로 대체(절차는 문서로 남김).
4. CSRF 폼토큰 등 "여유 시" 생략(SameSite 1차 방어 유지).
> 절대 희생 금지: 로그인 필수(FR-2), **앱레벨 소유자 필터**, 키 보안, `.env`·`DATABASE_URL` 미커밋, **모듈별 핸드오프 작성**.
