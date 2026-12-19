"""DB 계층 (M3) — 이식 가능한 저장소.

근거: docs/2_TECH_SPEC.md §2.6(데이터모델)·§2.7(접근통제)·§2.12(.env)·§2.13.

설계 요지
---------
* **SQLAlchemy 2.0** ORM. 물리 스키마의 정본(定本)은 `DB/schema.sql`(Postgres,
  pgcrypto/jsonb/RLS 준비). 이 모듈의 ORM 모델은 그 테이블을 **그대로 반영**하되,
  타입을 **이식 가능**하게 선언해 로컬 Postgres·Supabase Postgres는 물론,
  테스트용 in-memory SQLite 에서도 동일 코드가 돈다.
* **접속**은 `.env` 의 `DATABASE_URL`(형식:
  `postgresql+psycopg://user:pass@localhost:5432/groupingdb`) 하나로 결정 →
  값만 교체하면 로컬↔Supabase 이식(§2.5).
* **소유자 범위 강제**: 모든 조회/수정 함수는 `owner_id` 를 필수 인자로 받아
  `where owner_id = :owner_id` 를 항상 건다(앱 레벨 소유자 통제, §2.7).

공개 인터페이스는 `__all__` 참고. 웹·인증 의존 없음(M4/M5가 결합).
"""

from __future__ import annotations

import os
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator, Optional, Sequence

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    Text,
    Uuid,
    create_engine,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Engine
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    sessionmaker,
)

__all__ = [
    # 모델
    "Base",
    "Member",
    "Grouping",
    "GroupingAssignment",
    # 엔진/세션
    "load_dotenv",
    "get_database_url",
    "make_engine",
    "get_engine",
    "get_sessionmaker",
    "session_scope",
    "get_db",
    "init_schema",
    "reset_engine",
    # 리포지토리(모두 owner_id 범위)
    "upsert_members",
    "list_members",
    "members_to_records",
    "save_grouping",
    "get_latest_grouping",
    "get_grouping",
    "list_groupings",
    "list_assignments",
    "build_prev_pairs_from_db",
]

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# jsonb(Postgres) / json(SQLite 등) 이식 타입
_JSONType = JSON().with_variant(JSONB, "postgresql")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# .env 로딩 (추가 의존성 없이 최소 구현) — DATABASE_URL 등
# ---------------------------------------------------------------------------
def load_dotenv(path: str | os.PathLike[str] | None = None, *, override: bool = False) -> dict[str, str]:
    """프로젝트 루트의 `.env`(또는 지정 경로)를 읽어 os.environ 에 주입.

    * 이미 설정된 환경변수는 기본적으로 덮어쓰지 않는다(override=False).
    * `KEY=VALUE` 라인만 처리(주석 `#`·빈 줄 무시, 양끝 따옴표 제거).
    * 반환: 이 호출로 적용(또는 확인)된 {KEY: VALUE} 매핑.
    파일이 없으면 조용히 빈 dict 반환(배포 환경은 .env 없이 환경변수만 쓸 수 있음).
    """
    env_path = Path(path) if path is not None else (PROJECT_ROOT / ".env")
    result: dict[str, str] = {}
    if not env_path.is_file():
        return result
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if not key:
            continue
        result[key] = value
        if override or key not in os.environ:
            os.environ[key] = value
    return result


def get_database_url(url: str | None = None) -> str:
    """사용할 DATABASE_URL 결정: 인자 > 환경변수(.env 포함).

    없으면 명확한 예외. (개인정보·시크릿이므로 값은 예외 메시지에 싣지 않는다.)
    """
    if url:
        return url
    load_dotenv()  # .env 가 있으면 환경변수로 반영(이미 있으면 유지)
    env_url = os.environ.get("DATABASE_URL")
    if not env_url:
        raise RuntimeError(
            "DATABASE_URL 이 설정되어 있지 않습니다. .env(.env.example 참고) 에 "
            "postgresql+psycopg://user:pass@localhost:5432/groupingdb 형식으로 지정하세요."
        )
    return env_url


# ---------------------------------------------------------------------------
# ORM 모델 (DB/schema.sql 반영 · 이식 가능 타입)
# ---------------------------------------------------------------------------
class Base(DeclarativeBase):
    pass


class Member(Base):
    """members — 인적사항 + 출석률 (M1 parse_and_merge 레코드의 영속 형태)."""

    __tablename__ = "members"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    gender: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    birth_year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    age: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    grade: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    attendance_rate: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    prev_group: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    def to_record(self) -> dict[str, Any]:
        """M1/M2 입력 계약 키로 변환(name, gender, age, birth_year, attendance_rate, prev_group)."""
        return {
            "name": self.name,
            "gender": self.gender,
            "age": self.age,
            "birth_year": self.birth_year,
            "attendance_rate": (
                float(self.attendance_rate) if self.attendance_rate is not None else None
            ),
            "prev_group": self.prev_group,
        }


class Grouping(Base):
    """groupings — 한 번의 조편성 실행 메타(M2 assign_groups 출력 요약)."""

    __tablename__ = "groupings"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    num_groups: Mapped[int] = mapped_column(Integer, nullable=False)
    params: Mapped[Optional[dict]] = mapped_column(_JSONType, nullable=True)
    score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # result["cost"]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class GroupingAssignment(Base):
    """grouping_assignments — 멤버↔조 배정(1-기반 group_no)."""

    __tablename__ = "grouping_assignments"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    grouping_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("groupings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    member_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("members.id", ondelete="CASCADE"), nullable=False
    )
    group_no: Mapped[int] = mapped_column(Integer, nullable=False)


# ---------------------------------------------------------------------------
# 엔진 / 세션 관리
# ---------------------------------------------------------------------------
def make_engine(url: str | None = None, *, echo: bool = False, **kwargs: Any) -> Engine:
    """DATABASE_URL(또는 인자 url)로 Engine 생성. 테스트는 sqlite URL 을 직접 넘길 수 있다.

    Supabase(배포)는 PgBouncer 트랜잭션 풀러(6543 포트)를 쓸 수 있는데, 이 모드에서는
    psycopg 의 자동 prepared statement 가 "prepared statement already exists" 류 오류를
    일으킬 수 있다. 따라서 Postgres 접속 시 기본으로 prepare_threshold=None(자동 prepare 비활성)
    을 넣어 트랜잭션 풀러·세션 풀러·직접 접속 모두에서 안전하게 동작하도록 한다.
    (SQLite 등 비-Postgres, 또는 호출자가 connect_args 를 직접 준 경우엔 건드리지 않는다.)
    """
    resolved = get_database_url(url)
    if resolved.startswith("postgresql") and "connect_args" not in kwargs:
        kwargs["connect_args"] = {"prepare_threshold": None}
    return create_engine(resolved, echo=echo, future=True, pool_pre_ping=True, **kwargs)


_engine: Engine | None = None
_SessionLocal: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    """프로세스 공용(lazy) Engine. DATABASE_URL 기반. M5 앱이 재사용."""
    global _engine
    if _engine is None:
        _engine = make_engine()
    return _engine


def get_sessionmaker() -> sessionmaker[Session]:
    global _SessionLocal
    if _SessionLocal is None:
        _SessionLocal = sessionmaker(bind=get_engine(), expire_on_commit=False, future=True)
    return _SessionLocal


def reset_engine() -> None:
    """엔진/세션팩토리 초기화(주로 테스트에서 URL 변경 시)."""
    global _engine, _SessionLocal
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _SessionLocal = None


@contextmanager
def session_scope(factory: sessionmaker[Session] | None = None) -> Iterator[Session]:
    """트랜잭션 경계 컨텍스트: 정상 종료 시 commit, 예외 시 rollback, 항상 close."""
    maker = factory or get_sessionmaker()
    session = maker()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_db() -> Iterator[Session]:
    """FastAPI 의존성(M5용). `db: Session = Depends(get_db)`.

    요청 처리 중 예외가 없으면 commit, 있으면 rollback 후 재전파.
    """
    maker = get_sessionmaker()
    session = maker()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def init_schema(engine: Engine | None = None) -> None:
    """ORM 메타데이터로 테이블 생성(테스트·개발 부트스트랩용).

    ⚠ 운영 Postgres 의 정본 스키마는 `DB/schema.sql`(pgcrypto·unique·RLS 준비)이다.
    이 함수는 SQLite 테스트나 빠른 로컬 부트스트랩에 쓰고, 실제 로컬/클라우드 Postgres
    에는 `DB/schema.sql` 적용을 권장한다(둘은 동일 구조를 반영).
    """
    Base.metadata.create_all(engine or get_engine())


# ---------------------------------------------------------------------------
# 리포지토리 — 모두 owner_id 범위 강제
# ---------------------------------------------------------------------------
def _as_uuid(value: Any) -> uuid.UUID:
    return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))


_MEMBER_FIELDS = ("gender", "age", "birth_year", "attendance_rate", "prev_group")


def upsert_members(
    session: Session, owner_id: Any, records: Iterable[dict[str, Any]]
) -> list[Member]:
    """M1 레코드 리스트를 members 에 저장(소유자별 이름 키 upsert).

    records 키: name(필수), gender, age, birth_year, attendance_rate, prev_group.
    같은 (owner_id, name) 이 있으면 **갱신**, 없으면 **삽입**. grade/active 는 건드리지 않음.
    반환: 입력 순서에 맞춘 Member 리스트(삽입/갱신된 영속 객체).
    """
    oid = _as_uuid(owner_id)
    recs = list(records)

    # 기존 멤버를 이름으로 선로드(소유자 범위)
    names = [str(r["name"]).strip() for r in recs if r.get("name") is not None]
    existing: dict[str, Member] = {}
    if names:
        rows = session.execute(
            select(Member).where(Member.owner_id == oid, Member.name.in_(names))
        ).scalars()
        for m in rows:
            existing[m.name] = m

    out: list[Member] = []
    for r in recs:
        if r.get("name") is None:
            raise ValueError("members 레코드에 name 이 없습니다.")
        name = str(r["name"]).strip()
        member = existing.get(name)
        if member is None:
            member = Member(owner_id=oid, name=name)
            session.add(member)
            existing[name] = member
        for field in _MEMBER_FIELDS:
            if field in r:
                setattr(member, field, r.get(field))
        out.append(member)

    session.flush()  # id 확정
    return out


def replace_members(
    session: Session, owner_id: Any, records: Iterable[dict[str, Any]]
) -> list[Member]:
    """업로드 교체: 그 소유자의 **현재 명단을 새 업로드로 교체**한다.

    서로 다른 청년부를 같은 계정에 올려도 섞이지 않도록, 업로드 시 기존 멤버를
    모두 **비활성화(active=False)** 한 뒤 새 레코드만 **활성(active=True)** 으로 둔다.
    `list_members`(기본 active_only=True)는 방금 올린 명단만 돌려주므로 조편성이
    두 청년부로 섞이지 않는다.

    **행을 삭제하지 않으므로**(= 비활성화만) 과거 편성 기록(groupings /
    grouping_assignments)과 '이전 조' 참조(build_prev_pairs_from_db)는 그대로
    보존된다 → 같은 청년부를 이어서 올릴 때 연도 간 중복 최소화가 계속 동작한다.
    같은 이름이 다시 올라오면 기존 행을 갱신·재활성화한다(동일 id 유지).
    """
    oid = _as_uuid(owner_id)
    # 1) 현재 소유자의 모든 멤버 비활성화 (행은 유지 → 편성 이력 보존)
    session.execute(
        update(Member)
        .where(Member.owner_id == oid)
        .values(active=False)
        .execution_options(synchronize_session=False)
    )
    session.flush()
    # 2) 새 레코드 upsert 후 활성화 (방금 올린 명단만 active)
    out = upsert_members(session, oid, records)
    for m in out:
        m.active = True
    session.flush()
    return out


def list_members(
    session: Session, owner_id: Any, *, active_only: bool = True
) -> list[Member]:
    """소유자 범위 멤버 목록(이름 정렬). active_only=True 면 active 인 멤버만."""
    oid = _as_uuid(owner_id)
    stmt = select(Member).where(Member.owner_id == oid)
    if active_only:
        stmt = stmt.where(Member.active.is_(True))
    stmt = stmt.order_by(Member.name)
    return list(session.execute(stmt).scalars())


def members_to_records(members: Sequence[Member]) -> list[dict[str, Any]]:
    """Member ORM 리스트 → M1/M2 입력 레코드 dict 리스트(순서 보존).

    M5 사용 패턴:
        members = list_members(session, owner_id)
        records = members_to_records(members)
        result  = assign_groups(records, k, ...)
        save_grouping(session, owner_id, result, members)   # 동일 순서
    """
    return [m.to_record() for m in members]


def save_grouping(
    session: Session,
    owner_id: Any,
    result: dict[str, Any],
    members: Sequence[Member],
) -> Grouping:
    """M2 assign_groups 출력을 groupings + grouping_assignments 로 저장.

    매핑:
      score  <- result["cost"]
      params <- {"weights", "seed", "cost_breakdown"}
      group_no <- result["assignment"][i]  (1-기반, 입력 멤버 순서)
    `members` 는 assign_groups 입력에 쓴 **그 순서의 Member 리스트**여야 한다
    (members_to_records 로 레코드를 만든 바로 그 리스트).
    """
    oid = _as_uuid(owner_id)
    assignment = result.get("assignment")
    if assignment is None:
        raise ValueError("result 에 'assignment' 가 없습니다(assign_groups 출력 필요).")
    members = list(members)
    if len(assignment) != len(members):
        raise ValueError(
            f"assignment 길이({len(assignment)}) 와 members 길이({len(members)}) 불일치."
        )

    params = {
        "weights": result.get("weights"),
        "seed": result.get("seed"),
        "cost_breakdown": result.get("cost_breakdown"),
    }
    grouping = Grouping(
        owner_id=oid,
        num_groups=int(result.get("num_groups") or len(set(assignment))),
        params=params,
        score=(float(result["cost"]) if result.get("cost") is not None else None),
    )
    session.add(grouping)
    session.flush()  # grouping.id 확정

    for member, group_no in zip(members, assignment):
        if member.owner_id != oid:
            raise ValueError("members 에 다른 소유자의 레코드가 섞여 있습니다.")
        session.add(
            GroupingAssignment(
                grouping_id=grouping.id,
                owner_id=oid,
                member_id=member.id,
                group_no=int(group_no),
            )
        )
    session.flush()
    return grouping


def get_latest_grouping(session: Session, owner_id: Any) -> Grouping | None:
    """소유자의 가장 최근 groupings 1건(없으면 None)."""
    oid = _as_uuid(owner_id)
    stmt = (
        select(Grouping)
        .where(Grouping.owner_id == oid)
        .order_by(Grouping.created_at.desc(), Grouping.id.desc())
        .limit(1)
    )
    return session.execute(stmt).scalars().first()


def get_grouping(session: Session, owner_id: Any, grouping_id: Any) -> Grouping | None:
    """id 로 groupings 1건 조회(소유자 범위 — 타 소유자면 None)."""
    oid = _as_uuid(owner_id)
    gid = _as_uuid(grouping_id)
    stmt = select(Grouping).where(Grouping.id == gid, Grouping.owner_id == oid)
    return session.execute(stmt).scalars().first()


def list_groupings(session: Session, owner_id: Any) -> list[Grouping]:
    """소유자의 groupings 목록(최신순)."""
    oid = _as_uuid(owner_id)
    stmt = (
        select(Grouping)
        .where(Grouping.owner_id == oid)
        .order_by(Grouping.created_at.desc(), Grouping.id.desc())
    )
    return list(session.execute(stmt).scalars())


def list_assignments(
    session: Session, owner_id: Any, grouping_id: Any
) -> list[GroupingAssignment]:
    """특정 grouping 의 배정 목록(소유자 범위)."""
    oid = _as_uuid(owner_id)
    gid = _as_uuid(grouping_id)
    stmt = (
        select(GroupingAssignment)
        .where(
            GroupingAssignment.owner_id == oid,
            GroupingAssignment.grouping_id == gid,
        )
        .order_by(GroupingAssignment.group_no)
    )
    return list(session.execute(stmt).scalars())


def build_prev_pairs_from_db(
    session: Session, owner_id: Any, grouping_id: Any | None = None
) -> set[frozenset]:
    """직전(또는 지정) grouping 에서 '같은 조였던 이름 쌍 집합 P' 재구성.

    반환은 `set[frozenset({name1, name2})]` — M2 `assign_groups(..., prev_pairs=P)` 에
    그대로 넘길 수 있다(엔진이 iterable of pair 를 정규화). 직전 편성이 없으면 빈 집합.
    """
    oid = _as_uuid(owner_id)
    grouping = (
        get_grouping(session, oid, grouping_id)
        if grouping_id is not None
        else get_latest_grouping(session, oid)
    )
    if grouping is None:
        return set()

    rows = session.execute(
        select(Member.name, GroupingAssignment.group_no)
        .join(GroupingAssignment, GroupingAssignment.member_id == Member.id)
        .where(
            GroupingAssignment.grouping_id == grouping.id,
            GroupingAssignment.owner_id == oid,
            Member.owner_id == oid,
        )
    ).all()

    by_group: dict[int, list[str]] = {}
    for name, group_no in rows:
        by_group.setdefault(int(group_no), []).append(str(name))

    pairs: set[frozenset] = set()
    for roster in by_group.values():
        for i in range(len(roster)):
            for j in range(i + 1, len(roster)):
                if roster[i] != roster[j]:
                    pairs.add(frozenset((roster[i], roster[j])))
    return pairs
