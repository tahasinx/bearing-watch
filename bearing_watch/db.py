import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path

from sqlalchemy import JSON, DateTime, Dialect, ForeignKey, LargeBinary, String, UniqueConstraint, create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.types import TypeDecorator


class Utc(TypeDecorator[datetime]):
    """SQLite forgets time zones. Everything is stored in UTC and comes back saying so."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        return value.astimezone(UTC) if value else None

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        return value if value is None or value.tzinfo else value.replace(tzinfo=UTC)


class Base(DeclarativeBase):
    type_annotation_map = {datetime: Utc, dict: JSON, list: JSON, str: String(200)}  # noqa: RUF012


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    role: Mapped[str]  # engineer or viewer
    password: Mapped[str]
    active: Mapped[bool] = mapped_column(default=True)


class Login(Base):
    """Only a hash of the cookie is kept. Deleting the row signs the browser out."""

    __tablename__ = "logins"
    token: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    ends_at: Mapped[datetime]


class ApiKey(Base):
    __tablename__ = "api_keys"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    start: Mapped[str]
    hash: Mapped[str] = mapped_column(unique=True)
    made_at: Mapped[datetime]
    used_at: Mapped[datetime | None]
    revoked: Mapped[bool] = mapped_column(default=False)


class Machine(Base):
    __tablename__ = "machines"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    place: Mapped[str] = mapped_column(default="")
    bearing: Mapped[str]
    balls: Mapped[int]
    ball_mm: Mapped[float]
    pitch_mm: Mapped[float]
    angle_deg: Mapped[float] = mapped_column(default=0.0)
    rpm: Mapped[float]
    watch_mm_s: Mapped[float] = mapped_column(default=4.5)
    act_mm_s: Mapped[float] = mapped_column(default=7.1)
    # Everything measured before a new bearing went in belongs to the old one.
    since: Mapped[datetime]
    state: Mapped[str] = mapped_column(default="new")


class Measurement(Base):
    __tablename__ = "measurements"
    __table_args__ = (UniqueConstraint("machine_id", "at"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    machine_id: Mapped[int] = mapped_column(ForeignKey("machines.id"), index=True)
    at: Mapped[datetime]
    rpm: Mapped[float]
    rate: Mapped[float]
    temperature: Mapped[float | None]
    velocity: Mapped[float]
    impacts: Mapped[float]
    kurtosis: Mapped[float]
    crest: Mapped[float]
    knock_outer: Mapped[float]
    knock_inner: Mapped[float]
    knock_ball: Mapped[float]
    defect: Mapped[str | None]
    state: Mapped[str]
    # What was said that day, kept so that it can be held against what really happened.
    low: Mapped[float | None]
    middle: Mapped[float | None]
    high: Mapped[float | None]
    signal: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[int] = mapped_column(primary_key=True)
    machine_id: Mapped[int] = mapped_column(ForeignKey("machines.id"), index=True)
    state: Mapped[str]
    defect: Mapped[str | None]
    low: Mapped[float | None]
    high: Mapped[float | None]
    at: Mapped[datetime]
    seen_by: Mapped[str | None]
    seen_at: Mapped[datetime | None]
    ended_at: Mapped[datetime | None]
    # None: nobody else has to know. False: still to be passed on to Asset Care.
    passed_on: Mapped[bool | None]


class Service(Base):
    """A bearing that was replaced, and what was found inside. This is how the app learns whether it was right."""

    __tablename__ = "services"
    id: Mapped[int] = mapped_column(primary_key=True)
    machine_id: Mapped[int] = mapped_column(ForeignKey("machines.id"), index=True)
    on: Mapped[date]
    by: Mapped[str]
    found: Mapped[str]  # outer, inner, ball, none, unknown
    note: Mapped[str] = mapped_column(String(1000), default="")
    said: Mapped[str | None]
    said_state: Mapped[str]
    failed: Mapped[bool] = mapped_column(default=False)
    low: Mapped[float | None]
    high: Mapped[float | None]


class Database:
    def __init__(self, url: str) -> None:
        self.url = url
        lite = url.startswith("sqlite")
        if lite and ":///" in url and (path := url.split(":///", 1)[1]):
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.engine: Engine = create_engine(url, connect_args={"timeout": 20} if lite else {}, pool_pre_ping=not lite)
        if lite:
            event.listen(self.engine, "connect", _prepare_sqlite)
        self._sessions = sessionmaker(self.engine, expire_on_commit=False)

    def migrate(self) -> None:
        from alembic import command
        from alembic.config import Config

        config = Config()
        config.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
        with self.engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")

    @contextmanager
    def session(self) -> Iterator[Session]:
        """Saved together at the end, or not at all."""
        with self._sessions() as session, session.begin():
            yield session


def _prepare_sqlite(connection, _record) -> None:  # type: ignore[no-untyped-def]
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA journal_mode=WAL")


def default_url() -> str:
    return os.environ.get("DATABASE_URL") or "sqlite:///data/bearing-watch.db"
