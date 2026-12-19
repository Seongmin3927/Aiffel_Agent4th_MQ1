# 청년부 조편성 보조 웹앱

청년부 **출석부·인적사항(엑셀/CSV)** 을 업로드하면 **성비·출석률·나이 균형 + 이전 조원 중복 최소화**를 반영한 다음 연도 **조편성 초안**을 자동 생성하는, **로그인한 사용자만** 쓰는 웹앱(MVP).

- 🌐 **라이브 서비스**: https://aiffel-agent4th-mq1.onrender.com
- 💻 **소스 저장소**: https://github.com/Seongmin3927/Aiffel_Agent4th_MQ1

> **버전 v1.1.0** · 업데이트 **2026-12-19 17:55 (KST)** — 출석률 산정 방식 변경(상세: 아래 §9 변경 이력)

---

## 1. 서비스 개요

교회 청년부는 매년 다음 연도 **조(소그룹) 편성**을 한다. 담당자는 출석부와 인적사항을 보고 성비·나이·출석률이 한쪽에 쏠리지 않도록, 가능하면 작년과 같은 조원끼리 또 묶이지 않도록 **수작업**으로 배치한다 — 오래 걸리고 균형 맞추기도 어렵다.

이 앱은 업로드한 데이터를 기반으로 **균형 잡힌 조편성 초안을 자동 생성**해 담당자의 수작업을 줄인다.

### 타겟 사용자
- 교회 청년부 **조편성 담당자(리더/간사)** — 소수의 운영자.
- 개인정보(이름·성별·나이 등)를 다루므로 **로그인한 사용자만** 접근 가능.

### 해결하는 문제
- 여러 기준(**성비·출석률·나이**)을 **동시에** 균형 맞추기 어렵다.
- **이전 편성과 겹치지 않게** 하려면 과거 데이터를 일일이 대조해야 한다.
- 엑셀 수작업은 반복적이고 실수가 잦다.

> 자세한 기획은 [기획 문서(PRD) — `docs/1_PRD.md`](docs/1_PRD.md) 참고.

---

## 2. 시연 (스크린샷)

실제 **배포 서비스**(https://aiffel-agent4th-mq1.onrender.com)에서 로그인부터 조편성까지 동작을 확인한 화면이다.

### ① 로그인 — 로그인한 사용자만 접근
개인정보를 다루므로 **로그인 필수**다. 인증은 직접 구현하지 않고 검증된 **Supabase Auth**에 위임했다. 비로그인 상태로 데이터 화면에 접근하면 로그인 화면으로 돌려보낸다.

![로그인 화면](docs/screenshots/1_login.jpg)

### ② 로그인 후 홈 — 3단계 안내
로그인하면 상단 메뉴(업로드·명단·조편성)와 **①업로드 → ②명단 확인 → ③조편성 실행** 3단계 흐름이 안내된다.

![로그인 후 홈](docs/screenshots/2_home.jpg)

### ③ 파일 업로드 — 인적사항 + 출석부
**인적사항 파일**(이름·성별·나이/출생연도·기존조)과 **출석부 파일**(이름·모임별 출석) 2개를 올린다. `.xlsx`·`.csv`를 지원하며, **이름을 기준으로 병합**하고 **출석률을 자동 계산**한다.

![파일 업로드](docs/screenshots/3_upload.jpg)

### ④ 명단 확인 — 병합 결과(44명)
업로드·병합 결과로 **총 44명**의 명단이 저장된다. 이름·성별·나이와 함께 **자동 계산된 출석률**, 그리고 **기존조(작년 조)** 가 표시된다. 데이터는 **Supabase Postgres**에 사용자(owner)별로 저장된다.

![명단 44명](docs/screenshots/4_members.jpg)

### ⑤ 조편성 결과 — 균형 배정 + 저장
조 개수(예: **6개**)를 입력하면, **성비·출석률·나이 균형**과 **이전 조원 중복 최소화**를 반영한 조편성 초안을 생성한다. 각 조의 **인원·성비·평균 출석률·평균 나이**가 고르게 분포한다(아래 예: 평균 출석률 26~28%, 평균 나이 ~32로 균등). 결과는 저장되어 **다음 편성 때 "이전 조"로 자동 참조**된다.

![조편성 결과](docs/screenshots/5_result.jpg)

---

## 3. 주요 기능

- 🔐 **회원가입 · 로그인 · 로그아웃** (Supabase Auth, 가입 개방 / 로그인 필수)
- 📤 **엑셀/CSV 업로드 · 파싱 · 이름 기준 병합**, 출석률 자동 산출
- ⚖️ **조편성 엔진** — 성비·출석률·나이 균형 + 이전 조원 중복 최소화(휴리스틱: random-restart + swap)
- 📊 **조별 통계** — 인원·성비·평균 출석률·평균 나이
- 🕑 **편성 기록 저장** — 직전 결과를 다음 편성의 "이전 조"로 사용
- 👤 **소유자 접근통제** — 각 사용자는 자신이 올린 데이터·결과만 조회

---

## 4. 기술 스택

| 구분 | 기술 |
|------|------|
| 백엔드 | Python 3.11 · **FastAPI** · Uvicorn |
| 프론트엔드 | **Jinja2** 템플릿 + 최소 CSS (단일 서비스) |
| 데이터 처리 | pandas · openpyxl |
| DB 접근 | SQLAlchemy · psycopg |
| DB / 인증 | **Supabase** (Postgres + Auth, JWT) |
| 배포 | **Render** (GitHub 연동, `render.yaml` Blueprint) |

구조: `front/`(템플릿·정적파일) · `back/`(FastAPI·파싱·엔진·DB·인증) · `DB/`(스키마·RLS·샘플데이터)

---

## 5. 문서

| 문서 | 내용 |
|------|------|
| [docs/1_PRD.md](docs/1_PRD.md) | **기획 문서(PRD)** — 개요·타겟·문제·목표·기능 요구사항 |
| [docs/2_TECH_SPEC.md](docs/2_TECH_SPEC.md) | 기술 명세 — 아키텍처·데이터모델·인증·알고리즘·보안 |
| [docs/3_WORK_UNITS.md](docs/3_WORK_UNITS.md) | 단위 작업(M0~M6) 명세·진행 상태 |
| [docs/4_FINAL_CHECKLIST.md](docs/4_FINAL_CHECKLIST.md) | 완료 체크리스트 |
| [docs/progress/](docs/progress/) | 모듈별 작업 핸드오프(배포 포함) |
| [retrospective.md](retrospective.md) | **회고록** — AI와 협업하며 배운 점·어려웠던 점 |

---

## 6. 로컬 실행

```powershell
# 1) 루트에 .env 작성 (.env.example 참고): SUPABASE_URL / SUPABASE_ANON_KEY /
#    SUPABASE_JWT_SECRET / DATABASE_URL / APP_ENV
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn back.main:app --reload
```

- `DATABASE_URL` 미설정 시 로컬은 SQLite(`dev.db`)로 폴백해 바로 띄울 수 있다.
- 실제 Postgres/Supabase 연결은 `DATABASE_URL` 값만 교체하면 된다(이식 가능 설계).

---

## 7. 보안

- **로그인 필수** — 비로그인은 데이터 화면/API 접근 불가.
- 세션은 **httpOnly 쿠키**(배포 시 Secure), 토큰을 클라이언트 JS에 노출하지 않음.
- Supabase **`service_role` 키·JWT 시크릿은 서버 전용** — 저장소·템플릿에 커밋하지 않음(공개물엔 anon 키만).
- **소유자 접근통제**: 모든 데이터 쿼리를 `owner_id`로 범위 제한 + Supabase **RLS**(행 수준 보안) 적용.
- `.env`·`DATABASE_URL`·`.mcp.json` 등 시크릿은 `.gitignore`로 제외.

> 실사용 공개 전 보강 과제(이메일 확인·CAPTCHA/rate limit·HS256→ES256 등)는 [docs/4_FINAL_CHECKLIST.md](docs/4_FINAL_CHECKLIST.md) §F 및 배포 핸드오프에 정리.

---

## 8. 과제 산출물

| 요구사항 | 위치 |
|---|---|
| 실행 가능한 웹 서비스 | 라이브 URL + GitHub 저장소(위 링크) |
| 기획 문서(PRD) | [docs/1_PRD.md](docs/1_PRD.md) |
| 회고록 | [retrospective.md](retrospective.md) |
| 시연 | 본 README **§2 시연(스크린샷)** |

---

## 9. 변경 이력

| 버전 | 일시 (KST) | 내용 |
|---|---|---|
| **v1.1.0** | 2026-12-19 17:55 | **출석률 산정 방식(통계 기술) 변경** — 실제 진행된 주차만 분모에 포함하고, 모임종류별 비율을 평균. **사유: 출석률 과소평가 및 왜곡 방지.** (영향: 샘플 44명 평균 27.2%→45.4%, 상대 순위 유지) |
| v1.0.0 | 2026-12-18 | MVP 최초 배포 — 업로드·파싱·조편성·인증·Render/Supabase 배포, 라이브 URL 공개 |

> 전체 변경 로그는 [CHANGELOG.md](CHANGELOG.md) 참고.
