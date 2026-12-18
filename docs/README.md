# 청년부 조편성 보조 웹앱 — 계획 문서 인덱스

> 출석부·인적사항 데이터로 다음 연도 조편성을 돕는 웹앱 (MVP)
> 최종 수정: 2026-12-18

이 폴더(`docs/`)는 **작업 전 계획 문서**다. 이 프로젝트의 모든 작업/세션은 **코딩·변경 전에 이 문서들을 먼저 읽는다**(루트 [`../CLAUDE.md`](../CLAUDE.md) 참조).

## 📂 문서 목록
| # | 문서 | 내용 | 언제 보나 |
|---|------|------|-----------|
| 0 | [`../CLAUDE.md`](../CLAUDE.md) | 루트 규칙(문서 선독·모듈=세션·**보안 절대원칙**) | **세션 시작 시 가장 먼저** |
| 1 | [1_PRD.md](1_PRD.md) | 제품 요구사항·스코프·결정 로그 | 무엇을/왜 |
| 2 | [2_TECH_SPEC.md](2_TECH_SPEC.md) | 스택·아키텍처·데이터모델·인증·알고리즘·보안·이식 | 어떻게 |
| 3 | [3_WORK_UNITS.md](3_WORK_UNITS.md) | 구현 모듈 **M0~M6**·세션 규칙·진행 상태표 | 지금 무슨 작업 |
| 4 | [4_FINAL_CHECKLIST.md](4_FINAL_CHECKLIST.md) | 완료 판정 체크리스트(A~G) | 끝났는지 판정 |
| 5 | [progress/](progress/) | 모듈별 **핸드오프**(세션 간 인계 기록) | 직전 모듈 상태 확인 |
| — | 본 문서 README | 문서 인덱스·작업 흐름 | 진입점 |

## 🧭 작업 인덱스 — 어떤 작업엔 뭘 읽나

### 공통 선독 (모든 세션 시작 시, 순서대로)
1. 루트 [`../CLAUDE.md`](../CLAUDE.md) — 규칙·**보안 절대원칙**
2. 본 README → [1_PRD.md](1_PRD.md)(무엇을/왜) → [2_TECH_SPEC.md](2_TECH_SPEC.md)(어떻게)
3. [3_WORK_UNITS.md](3_WORK_UNITS.md) — §3.1 세션 규칙 · §3.2 핸드오프 양식 · 진행 상태표에서 **내 모듈** 확인
4. **[progress/](progress/) 의 직전 핸드오프** (가장 최근 `M<n>_*_handoff.md`) — 선행 모듈의 상태·인터페이스·주의사항
> 작업은 **모듈 1개 = 세션 1개**. 끝나면 핸드오프 작성 + 상태표/[체크리스트](4_FINAL_CHECKLIST.md) 갱신.

### 모듈(M0~M6)별 읽기 인덱스
> 위 공통 선독에 더해, 해당 모듈 세션이 **집중해서 볼 절(§)** 과 **직접 읽어야 할 선행 핸드오프**.

| 모듈(세션) | 핵심으로 읽을 것 | 산출 핸드오프 |
|-----------|------------------|---------------|
| **M0** 스캐폴드·스키마 확정 | TECH_SPEC §2.4(폴더)·§2.6(DDL)·§2.12(env) · WORK_UNITS "M0" · [DB/sample_data/README](../DB/sample_data/README.md) | `M0_scaffold_handoff.md` ✅ |
| **M1** 파싱 | **M0 핸드오프(확정 스키마)** · TECH_SPEC §2.6 · PRD §1.8 · WORK_UNITS "M1" | `M1_parsing_handoff.md` |
| **M2** 조편성 엔진 | **M0 핸드오프** · TECH_SPEC **§2.10(알고리즘)** · PRD FR-7 · WORK_UNITS "M2" | `M2_grouping_handoff.md` |
| **M3** DB 계층 | TECH_SPEC §2.6(DDL)·**§2.7(소유자통제)**·§2.13 · WORK_UNITS "M3" | `M3_db_handoff.md` |
| **M4** 인증 | TECH_SPEC **§2.8(인증)**·§2.11 · PRD §1.7 · WORK_UNITS "M4" | `M4_auth_handoff.md` |
| **M5** 웹 통합·템플릿 | **M1~M4 핸드오프** · TECH_SPEC §2.3·§2.9(라우트) · PRD §1.5 · CHECKLIST **A·G** | `M5_web_handoff.md` |
| **M6** 배포·이식 | **M5 핸드오프** · TECH_SPEC §2.5·§2.13 · CHECKLIST **B·D·F** · 운영=MCP 우선 | `M6_deploy_handoff.md` |

> 모듈 의존·순서 그래프: [3_WORK_UNITS.md](3_WORK_UNITS.md) §3.3. (M1~M4는 M0 뒤에서 병렬 가능, M5에서 결합)

## ⚡ 핵심 요약 (한눈에)
- **스택**: Python / FastAPI + Jinja2 단일 서비스(`front`·`back`·`DB` 3폴더)
- **DB**: **1단계 로컬 Postgres → 2단계 Supabase로 이식** (`DATABASE_URL` 교체, SQLAlchemy/psycopg)
- **인증**: **Supabase Auth 위임**(처음부터 클라우드), 가입 개방 + **로그인 필수**
- **접근통제**: 로컬=앱 레벨 소유자 필터, Supabase 이식 후=RLS 추가
- **운영**: Render·Supabase **MCP 우선 / CLI 보조**, 배포는 Render(GitHub 연동)
- **핵심 기능**: xlsx/csv 업로드 → **성비·출석률·나이 균형 + 이전 조원 중복 최소화** 조편성 초안
- **절대 희생 금지**: 로그인 필수, 앱레벨 소유자 필터, 키 보안, `.env`·`DATABASE_URL` 미커밋

## ▶️ 로컬 실행 (요약)
```powershell
# 1) 로컬 Postgres 기동 (로컬 설치 또는 Docker)
#    docker compose -f DB/docker-compose.yml up -d
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
# .env 작성(.env.example 참고), DB/schema.sql 을 로컬 DB에 적용
uvicorn back.main:app --reload
```
상세·이식 절차: [2_TECH_SPEC.md](2_TECH_SPEC.md) §2.13

## ⏱ 제약
- 전체 가용 시간 **5시간(계획 포함)** — ruthless MVP. 밀리면 [3_WORK_UNITS.md](3_WORK_UNITS.md) "희생 순서"를 따른다.
