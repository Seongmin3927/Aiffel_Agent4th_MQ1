"""M1 파싱 모듈 독립 테스트.

실행(루트에서):  .\\.venv\\Scripts\\python.exe -m pytest -q

(1) 더미 2종 파싱→병합→출석률 정상(행수·값 범위 0~1).
(2) 오류 케이스: 잘못된 확장자 / 필수 컬럼 누락 / 빈 파일 / 깨진 파일 → 명확한 예외.
"""

from __future__ import annotations

import io
from pathlib import Path

import pandas as pd
import pytest

from back.parsing import (
    EmptyFileError,
    MissingColumnError,
    ParsingError,
    UnsupportedFileError,
    parse_and_merge,
    parse_attendance,
    parse_members,
)

# 저장소 루트 / 더미 파일 경로 (이 파일: <root>/back/tests/test_parsing.py)
ROOT = Path(__file__).resolve().parents[2]
MEMBERS_XLSX = ROOT / "DB" / "sample_data" / "members_sample.xlsx"
ATTEND_XLSX = ROOT / "DB" / "sample_data" / "attendance_sample.xlsx"

# 더미가 2026년 데이터이므로 나이 환산 기준연도 고정(테스트 결정성).
REF_YEAR = 2026

_have_samples = MEMBERS_XLSX.exists() and ATTEND_XLSX.exists()
requires_samples = pytest.mark.skipif(
    not _have_samples, reason="더미 데이터(DB/sample_data/*.xlsx)가 없습니다."
)


# ===========================================================================
# (1) 정상 경로 — 더미 데이터
# ===========================================================================


@requires_samples
def test_parse_members_dummy():
    recs = parse_members(MEMBERS_XLSX, ref_year=REF_YEAR)
    assert len(recs) == 44
    # 필수 키 존재
    for r in recs:
        assert set(r) >= {"name", "gender", "age", "birth_year", "prev_group"}
        assert r["name"]  # 비어있지 않음
    # 성별 매핑 남→M / 여→F, 각 22명
    genders = [r["gender"] for r in recs]
    assert genders.count("M") == 22
    assert genders.count("F") == 22
    # 나이는 27~40(출생연도 아님), birth_year 는 None
    ages = [r["age"] for r in recs]
    assert all(isinstance(a, int) and 27 <= a <= 40 for a in ages)
    assert all(r["birth_year"] is None for r in recs)
    # 기존조 존재(1~4조)
    assert all(r["prev_group"] for r in recs)


@requires_samples
def test_parse_attendance_dummy():
    agg = parse_attendance(ATTEND_XLSX)  # 기본: 전체 모임(모임종류별 집계)
    assert len(agg) == 44  # 4분기 합집합
    for name, per_label in agg.items():
        assert per_label  # 최소 한 종류 이상 집계
        for label, slot in per_label.items():
            assert slot["possible"] > 0  # 진행된 주차만 분모
            assert 0 <= slot["present"] <= slot["possible"]


@requires_samples
def test_parse_and_merge_dummy():
    recs = parse_and_merge(MEMBERS_XLSX, ATTEND_XLSX, ref_year=REF_YEAR)
    assert len(recs) == 44
    rates = [r["attendance_rate"] for r in recs]
    # 출석률은 모두 0.0~1.0 (float)
    assert all(isinstance(x, float) and 0.0 <= x <= 1.0 for x in rates)
    # 누락 없이 모두 채워짐
    assert all("attendance_rate" in r for r in recs)


@requires_samples
def test_merge_known_rates():
    """산정 방식(진행 주차만 분모·모임종류별 평균)의 알려진 값(±0.01)으로 회귀 고정."""
    recs = parse_and_merge(MEMBERS_XLSX, ATTEND_XLSX, ref_year=REF_YEAR)
    by = {r["name"]: r for r in recs}
    assert by["서연우"]["attendance_rate"] == pytest.approx(0.71, abs=0.01)
    assert by["조지호"]["attendance_rate"] == pytest.approx(0.28, abs=0.01)
    assert by["전수빈"]["attendance_rate"] == pytest.approx(0.04, abs=0.01)


@requires_samples
def test_sunday_only_denominator_differs():
    """특정 모임('주일예배')만 집계하면 전체 모임(기본)보다 분모가 작다."""
    allm = parse_attendance(ATTEND_XLSX)  # 기본: 전체 모임
    sunday = parse_attendance(ATTEND_XLSX, meeting_label="주일예배")  # 주일예배만

    def total_possible(per_label):
        return sum(v["possible"] for v in per_label.values())

    # 전체 모임의 분모가 주일예배보다 크다(여러 모임 포함).
    assert total_possible(allm["서연우"]) > total_possible(sunday["서연우"])


@requires_samples
def test_bytes_input_equivalent():
    """bytes 입력도 경로 입력과 동일 결과(포맷 자동판별)."""
    mb = MEMBERS_XLSX.read_bytes()
    ab = ATTEND_XLSX.read_bytes()
    from_path = parse_and_merge(MEMBERS_XLSX, ATTEND_XLSX, ref_year=REF_YEAR)
    from_bytes = parse_and_merge(mb, ab, ref_year=REF_YEAR)
    assert from_bytes == from_path


# ===========================================================================
# 변환 규칙 단위 테스트 (더미 불필요 — 인메모리 CSV)
# ===========================================================================


def _members_csv_bytes(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False).encode("utf-8")


def test_csv_members_and_birth_year_conversion():
    """CSV 지원 + '출생연도' 분기(2000↑→birth_year, 나이 환산)."""
    df = pd.DataFrame(
        {
            "기존조": ["1조", "2조"],
            "이름": ["홍길동", "김영희"],
            "성별": ["남", "여"],
            "나이_또는_출생연도": [30, 2000],  # 하나는 나이, 하나는 출생연도
        }
    )
    recs = parse_members(_members_csv_bytes(df), ref_year=2026)
    by = {r["name"]: r for r in recs}
    # 나이로 해석
    assert by["홍길동"]["age"] == 30
    assert by["홍길동"]["birth_year"] is None
    assert by["홍길동"]["gender"] == "M"
    # 출생연도로 해석 → 나이 환산
    assert by["김영희"]["birth_year"] == 2000
    assert by["김영희"]["age"] == 26  # 2026 - 2000
    assert by["김영희"]["gender"] == "F"


def test_name_whitespace_normalized():
    df = pd.DataFrame(
        {"이름": ["  김  철수 "], "성별": ["남"], "나이_또는_출생연도": [25]}
    )
    recs = parse_members(_members_csv_bytes(df))
    assert recs[0]["name"] == "김 철수"


# ===========================================================================
# (2) 오류 케이스
# ===========================================================================


def test_unsupported_extension(tmp_path):
    p = tmp_path / "data.pdf"
    p.write_bytes(b"%PDF-1.4 not really")
    with pytest.raises(UnsupportedFileError):
        parse_members(p)


def test_missing_required_column():
    # '성별' 누락
    df = pd.DataFrame({"이름": ["홍길동"], "나이_또는_출생연도": [25]})
    with pytest.raises(MissingColumnError) as exc:
        parse_members(_members_csv_bytes(df))
    assert "성별" in str(exc.value)


def test_empty_bytes():
    with pytest.raises(EmptyFileError):
        parse_members(b"")


def test_empty_file_zero_bytes(tmp_path):
    p = tmp_path / "empty.csv"
    p.write_bytes(b"")
    with pytest.raises(EmptyFileError):
        parse_members(p)


def test_header_only_no_rows():
    # 헤더만 있고 데이터 행이 없음
    df = pd.DataFrame({"이름": [], "성별": [], "나이_또는_출생연도": []})
    with pytest.raises(EmptyFileError):
        parse_members(_members_csv_bytes(df))


def test_corrupt_xlsx_bytes():
    # xlsx(zip) 시그니처지만 내용이 깨진 경우
    corrupt = b"PK\x03\x04" + b"\x00" * 50
    with pytest.raises(UnsupportedFileError):
        parse_members(corrupt)


def test_missing_file_path(tmp_path):
    with pytest.raises(ParsingError):
        parse_members(tmp_path / "does_not_exist.xlsx")


def test_old_xls_rejected():
    # 구형 .xls(OLE2) 매직바이트
    ole2 = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 20
    with pytest.raises(UnsupportedFileError):
        parse_members(ole2)
