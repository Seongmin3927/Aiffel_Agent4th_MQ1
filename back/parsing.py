"""M1 — 파싱 모듈 (순수 함수).

업로드된 인적사항(members) + 출석부(attendance) 파일을 읽어
**이름 키로 병합**하고 **출석률**을 산출한 정규화 레코드(list[dict])를 돌려준다.

설계 원칙 (CLAUDE.md / docs 참조):
- DB·웹·인증에 의존하지 않는 **순수 함수**만 둔다(그건 M3~M5).
- 입력은 **파일 경로(str/Path) 또는 bytes** 모두 받는다.
- .xlsx 와 .csv 를 모두 지원한다(FR-3). bytes 입력은 매직바이트로 포맷을 자동 판별.
- 개인정보·원본값을 로그로 남기지 않는다(보안 절대원칙).

확정 입력 스키마(M0 핸드오프 기준):
- members: 1시트, 컬럼 `기존조 / 이름 / 성별(남·여) / 나이_또는_출생연도`.
- attendance: 분기별 멀티헤더 시트. 행0=날짜, 행1=모임종류(주일예배/오후모임/청년모임/조별모임),
  열0=조, 열1=이름, 열2~=출석여부(bool). 분기별 명단이 다를 수 있음.

출석률 산정 (★핵심, 2026-12-19 변경 — 출석률 과소평가·왜곡 방지):
- **실제 진행된 주차만 분모에 포함**: 한 주차(열)에 아무도 출석하지 않았으면(그 열에 출석 True 가
  하나도 없으면) 아직 진행되지 않은/빈 주차로 보고 분모에서 제외한다.
- **모임종류별 비율의 평균**: 전체 모임(주일예배·오후모임·청년모임·조별모임 등)을 각각
  `출석 / 진행된 주차` 비율로 구한 뒤, 그 비율들을 **종류 균등 평균**해 출석률로 쓴다
  (`meeting_label=None` 이 기본값; 특정 라벨을 주면 그 종류만 집계).
- 분기별 명단이 다르므로, 각 사람은 **명단에 존재한 분기의 (진행된) 주차만** 집계 대상에 든다.
"""

from __future__ import annotations

import datetime
import io
import os
from pathlib import Path
from typing import Any, Union

import pandas as pd

__all__ = [
    "ParsingError",
    "UnsupportedFileError",
    "MissingColumnError",
    "EmptyFileError",
    "parse_members",
    "parse_attendance",
    "parse_and_merge",
    "SUNDAY_WORSHIP",
]

SourceType = Union[str, "os.PathLike[str]", bytes, bytearray]

# ---------------------------------------------------------------------------
# 예외 (FR-5: 오류 안내가 명확하도록 전용 예외를 둔다)
# ---------------------------------------------------------------------------


class ParsingError(Exception):
    """파싱 관련 모든 오류의 베이스."""


class UnsupportedFileError(ParsingError):
    """확장자/포맷이 .xlsx·.csv 가 아니거나 파일이 깨진 경우."""


class MissingColumnError(ParsingError):
    """필수 컬럼이 없는 경우."""


class EmptyFileError(ParsingError):
    """데이터 행이 없는(빈) 파일."""


# ---------------------------------------------------------------------------
# 상수 / 컬럼 별칭
# ---------------------------------------------------------------------------

SUNDAY_WORSHIP = "주일예배"  # 기본 출석률 분모로 쓰는 모임종류 라벨

# 멀티헤더 출석부에서 행0=날짜, 행1=모임라벨, 열0=조, 열1=이름, 행2~=데이터.
_ATT_LABEL_ROW = 1          # 모임종류 라벨이 있는 행
_ATT_DATA_START_ROW = 2     # 실제 데이터가 시작하는 행
_ATT_NAME_COL = 1           # 이름 열
_ATT_FIRST_VALUE_COL = 2    # 출석값이 시작하는 열

# members 컬럼 별칭 (strip 후 매칭). 첫 번째로 발견되는 것을 사용.
_NAME_ALIASES = ("이름", "성명", "name")
_GENDER_ALIASES = ("성별", "gender")
_AGE_ALIASES = ("나이_또는_출생연도", "나이또는출생연도", "나이", "출생연도", "생년", "age")
_PREV_GROUP_ALIASES = ("기존조", "이전조", "작년조", "조")

# 출생연도로 해석할 임계값(이 값 이상이면 '나이'가 아니라 '출생연도'로 본다).
_BIRTH_YEAR_THRESHOLD = 1900

_GENDER_MAP = {
    "남": "M", "남자": "M", "m": "M", "male": "M",
    "여": "F", "여자": "F", "f": "F", "female": "F",
}


# ---------------------------------------------------------------------------
# 입력 소스 처리 (경로 or bytes, 포맷 자동 판별)
# ---------------------------------------------------------------------------


def _detect_kind_from_bytes(data: bytes) -> str:
    """매직바이트로 'xlsx' / 'csv' 판별. xlsx(=zip)는 'PK\\x03\\x04'로 시작."""
    if data[:4] == b"PK\x03\x04":
        return "xlsx"
    # 오래된 .xls(OLE2) 는 지원하지 않음 — 명확히 거절.
    if data[:4] == b"\xd0\xcf\x11\xe0":
        raise UnsupportedFileError(
            "구형 .xls(OLE2) 포맷은 지원하지 않습니다. .xlsx 또는 .csv 로 저장해 주세요."
        )
    return "csv"


def _coerce_source(source: SourceType) -> tuple[Any, str]:
    """다양한 입력을 (pandas가 읽을 수 있는 객체, kind) 로 변환.

    kind 는 'xlsx' 또는 'csv'. bytes 는 BytesIO 로 감싸고 매직바이트로 판별.
    경로는 존재·확장자를 검증한다.
    """
    if isinstance(source, (bytes, bytearray)):
        data = bytes(source)
        if not data:
            raise EmptyFileError("빈 파일입니다(0 바이트).")
        kind = _detect_kind_from_bytes(data)
        return io.BytesIO(data), kind

    # 경로류
    path = Path(os.fspath(source))
    if not path.exists():
        raise ParsingError(f"파일을 찾을 수 없습니다: {path.name}")
    if path.stat().st_size == 0:
        raise EmptyFileError(f"빈 파일입니다(0 바이트): {path.name}")
    ext = path.suffix.lower()
    if ext in (".xlsx", ".xlsm"):
        return path, "xlsx"
    if ext in (".csv", ".txt"):
        return path, "csv"
    if ext == ".xls":
        raise UnsupportedFileError(
            "구형 .xls 포맷은 지원하지 않습니다. .xlsx 또는 .csv 로 저장해 주세요."
        )
    raise UnsupportedFileError(
        f"지원하지 않는 확장자입니다: '{ext or '(없음)'}'. .xlsx 또는 .csv 만 가능합니다."
    )


def _read_single_table(source: SourceType, *, header: int | None = 0) -> pd.DataFrame:
    """members(단일 표) 또는 csv 출석부를 DataFrame 하나로 읽는다."""
    buf, kind = _coerce_source(source)
    try:
        if kind == "xlsx":
            df = pd.read_excel(buf, header=header)
        else:
            df = pd.read_csv(buf, header=header)
    except (EmptyFileError, ParsingError):
        raise
    except pd.errors.EmptyDataError as exc:
        raise EmptyFileError("빈 파일이거나 데이터가 없습니다.") from exc
    except Exception as exc:  # 깨진 파일 등
        raise UnsupportedFileError(
            "파일을 읽을 수 없습니다(손상되었거나 지원하지 않는 형식)."
        ) from exc
    return df


def _read_all_sheets(source: SourceType) -> dict[str, pd.DataFrame]:
    """출석부: xlsx 는 전 시트(멀티헤더이므로 header=None), csv 는 단일 시트."""
    buf, kind = _coerce_source(source)
    try:
        if kind == "xlsx":
            sheets = pd.read_excel(buf, sheet_name=None, header=None)
        else:
            sheets = {"sheet1": pd.read_csv(buf, header=None)}
    except (EmptyFileError, ParsingError):
        raise
    except pd.errors.EmptyDataError as exc:
        raise EmptyFileError("빈 출석부 파일입니다.") from exc
    except Exception as exc:
        raise UnsupportedFileError(
            "출석부 파일을 읽을 수 없습니다(손상되었거나 지원하지 않는 형식)."
        ) from exc
    if not sheets:
        raise EmptyFileError("시트가 없는 출석부 파일입니다.")
    return sheets


# ---------------------------------------------------------------------------
# 값 변환 헬퍼
# ---------------------------------------------------------------------------


def _norm_name(value: Any) -> str:
    """이름 정규화: 문자열화 + 양끝/내부 중복 공백 정리. 병합 키."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    return " ".join(str(value).split())


def _map_gender(value: Any) -> str | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    key = str(value).strip().lower()
    return _GENDER_MAP.get(key)


def _split_age_birth(value: Any, ref_year: int) -> tuple[int | None, int | None]:
    """`나이_또는_출생연도` 값을 (age, birth_year) 로 분해.

    값이 _BIRTH_YEAR_THRESHOLD(1900) 이상이면 출생연도로 보고 나이를 환산,
    아니면 나이로 사용한다.
    """
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None, None
    try:
        num = int(round(float(value)))
    except (TypeError, ValueError):
        return None, None
    if num >= _BIRTH_YEAR_THRESHOLD:
        birth_year = num
        age = ref_year - birth_year
        return (age if age >= 0 else None), birth_year
    return num, None


def _find_column(columns: list[str], aliases: tuple[str, ...]) -> str | None:
    """strip·소문자 무시 매칭으로 별칭 중 실제 존재하는 컬럼명을 찾는다."""
    norm_map = {str(c).strip().lower(): c for c in columns}
    for alias in aliases:
        got = norm_map.get(alias.strip().lower())
        if got is not None:
            return got
    return None


# ---------------------------------------------------------------------------
# 공개 함수 1: 인적사항 파싱
# ---------------------------------------------------------------------------


def parse_members(source: SourceType, *, ref_year: int | None = None) -> list[dict]:
    """인적사항 파일 → 멤버 레코드 list[dict].

    각 레코드 키: name, gender('M'/'F'/None), age, birth_year, prev_group.
    (attendance_rate 는 parse_and_merge 에서 채워진다.)
    """
    if ref_year is None:
        ref_year = datetime.date.today().year
    df = _read_single_table(source, header=0)
    if df.empty:
        raise EmptyFileError("인적사항에 데이터 행이 없습니다.")

    cols = list(df.columns)
    name_col = _find_column(cols, _NAME_ALIASES)
    gender_col = _find_column(cols, _GENDER_ALIASES)
    age_col = _find_column(cols, _AGE_ALIASES)
    prev_col = _find_column(cols, _PREV_GROUP_ALIASES)

    missing = []
    if name_col is None:
        missing.append("이름")
    if gender_col is None:
        missing.append("성별")
    if age_col is None:
        missing.append("나이_또는_출생연도")
    if missing:
        raise MissingColumnError(
            "인적사항에 필수 컬럼이 없습니다: " + ", ".join(missing)
        )

    records: list[dict] = []
    seen: set[str] = set()
    for _, row in df.iterrows():
        name = _norm_name(row[name_col])
        if not name:
            continue  # 이름 없는 행은 건너뛴다
        age, birth_year = _split_age_birth(row[age_col], ref_year)
        rec = {
            "name": name,
            "gender": _map_gender(row[gender_col]),
            "age": age,
            "birth_year": birth_year,
            "prev_group": (_norm_name(row[prev_col]) or None) if prev_col else None,
        }
        # 동명이인은 MVP에서 완벽 처리하지 않음(PRD §1.10). 첫 레코드를 유지.
        if name in seen:
            continue
        seen.add(name)
        records.append(rec)

    if not records:
        raise EmptyFileError("유효한 멤버(이름 있는 행)가 없습니다.")
    return records


# ---------------------------------------------------------------------------
# 공개 함수 2: 출석부 파싱 → 이름별 출석 집계
# ---------------------------------------------------------------------------


def parse_attendance(
    source: SourceType, *, meeting_label: str | None = None
) -> dict[str, dict[str, dict[str, int]]]:
    """출석부(멀티헤더 다분기) → {이름: {모임종류: {'present': int, 'possible': int}}}.

    산정 규칙(출석률 과소평가·왜곡 방지):
    - **실제 진행된 주차만 분모에 포함**한다. 한 주차(열)에 아무도 출석하지 않았으면
      (= 그 열에 출석 True 가 하나도 없으면) 아직 진행되지 않은/빈 주차로 보고 분모에서 제외한다.
    - 집계를 **모임종류(라벨)별로 분리**한다(비율 평균은 parse_and_merge 에서 수행).
    - meeting_label 가 None(기본)이면 전체 모임종류를 각각 집계하고,
      특정 라벨(예: '주일예배')을 주면 그 종류만 집계한다.
    - possible 은 '그 사람이 명단에 존재한 분기의, 해당 종류의 **실제 진행된** 주차 수'.
    """
    sheets = _read_all_sheets(source)
    agg: dict[str, dict[str, dict[str, int]]] = {}

    for _sheet_name, raw in sheets.items():
        if raw.shape[0] <= _ATT_DATA_START_ROW or raw.shape[1] <= _ATT_FIRST_VALUE_COL:
            continue  # 데이터가 없는 시트는 건너뛴다

        label_row = raw.iloc[_ATT_LABEL_ROW]
        data = raw.iloc[_ATT_DATA_START_ROW:]

        # 이름 있는 행만 대상(조 머리행/빈 행 제외)
        named_rows = [
            (name, row)
            for _, row in data.iterrows()
            if (name := _norm_name(row.iloc[_ATT_NAME_COL]))
        ]
        if not named_rows:
            continue

        # 집계 대상 열(라벨 필터) 선택
        candidate_cols = [
            (c, str(label_row.iloc[c]).strip())
            for c in range(_ATT_FIRST_VALUE_COL, raw.shape[1])
            if meeting_label is None
            or str(label_row.iloc[c]).strip() == meeting_label
        ]
        if not candidate_cols:
            continue

        # 실제 진행된 주차만: 이름 있는 행 중 1명 이상 출석한 열만 분모 대상으로 남긴다.
        held_cols = [
            (c, label)
            for (c, label) in candidate_cols
            if any(_truthy(row.iloc[c]) for _name, row in named_rows)
        ]
        if not held_cols:
            continue

        for name, row in named_rows:
            per_label = agg.setdefault(name, {})
            for c, label in held_cols:
                slot = per_label.setdefault(label, {"present": 0, "possible": 0})
                slot["possible"] += 1  # 진행된 주차 1회
                if _truthy(row.iloc[c]):
                    slot["present"] += 1
    return agg


def _truthy(value: Any) -> bool:
    """출석 셀을 bool 로 해석. True/1/'TRUE'/'O'/'출석' 등을 출석으로 본다."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    s = str(value).strip().lower()
    return s in ("true", "1", "1.0", "o", "y", "yes", "출석", "참석", "v", "✓", "o")


# ---------------------------------------------------------------------------
# 공개 함수 3: 병합 (인적사항 + 출석부 → 출석률 포함 레코드)
# ---------------------------------------------------------------------------


def parse_and_merge(
    members_source: SourceType,
    attendance_source: SourceType,
    *,
    meeting_label: str | None = None,
    ref_year: int | None = None,
) -> list[dict]:
    """인적사항 + 출석부를 **이름 키**로 병합해 출석률 포함 레코드를 돌려준다.

    출석률 = 모임종류별 비율(출석/진행된 주차)의 **종류 균등 평균**(기본 meeting_label=None).
    특정 모임만 쓰려면 라벨 전달. 진행되지 않은/빈 주차는 분모에서 제외한다.

    반환: list[dict], 각 레코드 키
      - name           : str (병합 키, 공백 정리됨)
      - gender         : 'M' | 'F' | None
      - age            : int | None
      - birth_year     : int | None
      - attendance_rate: float 0.0~1.0 (진행된 주차만 분모·모임종류별 평균, 데이터 없으면 0.0)
      - prev_group     : str | None (기존조, M2 '이전 조' 시드)
    """
    members = parse_members(members_source, ref_year=ref_year)
    attendance = parse_attendance(attendance_source, meeting_label=meeting_label)

    for rec in members:
        per_label = attendance.get(rec["name"])
        # 모임종류별 비율(출석/진행된 주차)을 구해 **종류 균등 평균**한다.
        label_rates = (
            [
                slot["present"] / slot["possible"]
                for slot in per_label.values()
                if slot["possible"] > 0
            ]
            if per_label
            else []
        )
        if label_rates:
            rate = sum(label_rates) / len(label_rates)
            # 부동소수 안전 클램프
            rec["attendance_rate"] = max(0.0, min(1.0, round(rate, 4)))
        else:
            rec["attendance_rate"] = 0.0
    return members
