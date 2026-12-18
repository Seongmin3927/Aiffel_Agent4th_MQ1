# 청년부 조편성 보조 웹앱

청년부 출석부·인적사항(엑셀/CSV)을 업로드하면 **성비·출석률·나이 균형 + 이전 조원 중복 최소화**를 반영한 다음 연도 조편성 초안을 생성하는, **로그인한 사용자만** 쓰는 웹앱(MVP).

> ⚠️ 초기 설정용 임시 README입니다. 구현이 진행되면 내용을 갱신합니다.

## 기술 스택

- Python 3.11+ / FastAPI + Jinja2 단일 서비스 / pandas·openpyxl
- DB·Auth: Supabase / 배포: Render(GitHub 연동)

## 문서

기획·설계 문서는 [`docs/`](docs/) 참고.

- [docs/README.md](docs/README.md) — 문서 인덱스
- [docs/1_PRD.md](docs/1_PRD.md) — 목표·스코프
- [docs/2_TECH_SPEC.md](docs/2_TECH_SPEC.md) — 기술 명세
- [docs/3_WORK_UNITS.md](docs/3_WORK_UNITS.md) — 작업 단위
- [docs/4_FINAL_CHECKLIST.md](docs/4_FINAL_CHECKLIST.md) — 완료 체크리스트

## 로컬 실행

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload
```

## 보안

- 로그인 필수, 세션은 httpOnly 쿠키.
- Supabase `service_role` 키 및 토큰은 서버 전용 — 저장소에 커밋하지 않음.
- `.env`, `.mcp.json` 등 시크릿 파일은 `.gitignore`로 제외.
