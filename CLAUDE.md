# CLAUDE.md — 청년부 조편성 보조 웹앱

이 파일은 이 프로젝트에서 작업하는 모든 세션(Claude 포함)이 **가장 먼저 읽는** 규칙이다.

## 🔴 작업 시작 전 필수 (반드시 선독)
**어떤 코드 작성·변경·배포도 하기 전에, `docs/`의 계획 문서를 먼저 읽는다.**
1. [docs/README.md](docs/README.md) — 문서 인덱스·작업 흐름
2. [docs/1_PRD.md](docs/1_PRD.md) — 목표·스코프(만들 것/안 만들 것)·결정 로그
3. [docs/2_TECH_SPEC.md](docs/2_TECH_SPEC.md) — 스택·아키텍처·데이터모델·인증·알고리즘·보안
4. [docs/3_WORK_UNITS.md](docs/3_WORK_UNITS.md) — 단위 작업·진행 상태표(다음 할 일)
5. [docs/4_FINAL_CHECKLIST.md](docs/4_FINAL_CHECKLIST.md) — 완료 판정

> 작업을 마치면 **[docs/3_WORK_UNITS.md](docs/3_WORK_UNITS.md) 상태표**와 **[docs/4_FINAL_CHECKLIST.md](docs/4_FINAL_CHECKLIST.md)** 를 갱신한다.

## 프로젝트 한 줄 요약
청년부 출석부·인적사항(엑셀/CSV)을 업로드하면 **성비·출석률·나이 균형 + 이전 조원 중복 최소화**를 반영한 다음 연도 조편성 초안을 생성하는, **로그인한 사용자만** 쓰는 웹앱(MVP).

## 기술 스택
- Python 3.11+ / **FastAPI + Jinja2 단일 서비스** / pandas·openpyxl
- DB·Auth: **Supabase**(처음부터 클라우드) / 배포: **Render**(GitHub 연동)

## 스코프 규칙
- **만든다**: 업로드·파싱, 조편성 엔진, 가입+로그인(가입 개방/로그인 필수), 로컬 실행 → Render 배포, 기본 보안.
- **안 만든다**: 출석 대시보드, 편성표 수동 미세조정, 가입 승인, 결제, 화려한 디자인, 분포 시각화.
- 스코프를 늘리기 전 [docs/1_PRD.md](docs/1_PRD.md)의 비목표를 확인한다. 밀리면 [docs/3_WORK_UNITS.md](docs/3_WORK_UNITS.md) "희생 순서"를 따른다.

## 🔒 보안 — 절대 원칙 (어떤 경우에도 희생 금지)
- 로그인 필수: 비로그인은 데이터 화면/API 접근 불가.
- 세션은 **httpOnly 쿠키**(배포 시 Secure), 토큰을 클라이언트 JS에 노출하지 않는다.
- Supabase **`service_role` 키는 서버 전용** — 클라이언트·템플릿·저장소에 절대 넣지 않는다.
- 모든 데이터 테이블 **RLS 활성화 + 소유자 정책**.
- **`.env`는 커밋 금지**(`.env.example`만). 시크릿은 환경변수로.
- 개인정보·토큰을 **URL·로그에 남기지 않는다**.

## 로컬 실행
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload
```

## 환경 메모
- OS: Windows 11 / Shell: PowerShell. (리눅스 명령은 그대로 쓰지 말 것)
- 폴더 구조·명령 상세는 [docs/2_TECH_SPEC.md](docs/2_TECH_SPEC.md) §2.10, §2.11.

## 커밋 규칙
- 민감파일(`.env` 등) 커밋 금지. 커밋 전 추적 대상 확인.
