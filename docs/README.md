# 청년부 조편성 보조 웹앱 — 계획 문서 인덱스

> 출석부·인적사항 데이터로 다음 연도 조편성을 돕는 웹앱 (MVP)
> 최종 수정: 2026-12-18

이 폴더(`docs/`)는 **작업 전 계획 문서**다. 이 프로젝트와 관련된 모든 작업/세션은 **코딩이나 변경 전에 이 문서들을 먼저 읽는다**(루트 [`../CLAUDE.md`](../CLAUDE.md) 참조).

## 📂 문서 목록
| # | 문서 | 내용 | 언제 보나 |
|---|------|------|-----------|
| 1 | [1_PRD.md](1_PRD.md) | 제품 요구사항·스코프·결정 로그 | 무엇을/왜 만드는지 확인 |
| 2 | [2_TECH_SPEC.md](2_TECH_SPEC.md) | 스택·아키텍처·데이터모델·인증·알고리즘·보안 | 어떻게 만드는지 |
| 3 | [3_WORK_UNITS.md](3_WORK_UNITS.md) | 단위 작업 W0~W9·진행 상태표 | 지금 무슨 작업을 할지 |
| 4 | [4_FINAL_CHECKLIST.md](4_FINAL_CHECKLIST.md) | 완료 판정 체크리스트 | 끝났는지 판정할 때 |
| — | 본 문서 README | 문서 인덱스·작업 흐름 | 진입점 |

## 🧭 작업 인덱스 (권장 흐름)
1. **[1_PRD.md](1_PRD.md)** 로 목표·스코프(만들 것/안 만들 것) 확인
2. **[2_TECH_SPEC.md](2_TECH_SPEC.md)** 로 설계·규칙 확인
3. **[3_WORK_UNITS.md](3_WORK_UNITS.md)** 의 상태표에서 다음 작업 선택 → 수행 → 상태 갱신(☐→☑)
4. 작업 후 관련 항목을 **[4_FINAL_CHECKLIST.md](4_FINAL_CHECKLIST.md)** 에서 체크

## ⚡ 핵심 요약 (한눈에)
- **스택**: Python / FastAPI + Jinja2 단일 서비스, DB·Auth는 Supabase, 배포는 Render(GitHub 연동)
- **인증**: 가입 개방 + **로그인 필수**, httpOnly 쿠키, RLS로 사용자별 데이터 격리
- **핵심 기능**: xlsx/csv 업로드 → **성비·출석률·나이 균형 + 이전 조원 중복 최소화** 조편성 초안
- **1단계**: FE/BE 로컬 실행(DB·Auth는 처음부터 Supabase) → **2단계**: FE/BE Render 배포
- **절대 희생 금지**: 로그인 필수, RLS·키 보안, `.env` 미커밋

## ▶️ 로컬 실행 (요약)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
# .env 작성 (.env.example 참고)
uvicorn app.main:app --reload
```
상세 절차: [2_TECH_SPEC.md](2_TECH_SPEC.md) §2.11

## ⏱ 제약
- 전체 가용 시간 **5시간(계획 포함)** — ruthless MVP. 밀리면 [3_WORK_UNITS.md](3_WORK_UNITS.md) "희생 순서"를 따른다.
