import json
import logging
import os
import re
from collections.abc import Iterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from threading import Event, Thread
from typing import Annotated, Literal

import httpx
import numpy as np
from fastapi import APIRouter, Cookie, Depends, FastAPI, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import auth, demo, watch
from .db import Alert, ApiKey, Database, Machine, Measurement, Service, User, default_url
from .errors import RuleError, missing
from .fleet import CATALOGUE
from .model import REPORT, Model, train
from .signals import Bearing

log = logging.getLogger("bearing_watch")
WEB = Path(os.environ.get("WEB_FOLDER") or Path(__file__).parent.parent / "web" / "dist")
LARGEST = 8 * 1024 * 1024
CONTENT_POLICY = (
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
    "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
)


class Shape(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


class LoginIn(Shape):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


class PasswordIn(Shape):
    current: str = Field(max_length=200)
    next: str = Field(max_length=200)


class Me(Shape):
    id: int
    name: str
    email: str
    role: str


class MachineIn(Shape):
    code: str
    name: str
    place: str = Field("", max_length=100)
    bearing: str = Field(max_length=40)
    balls: int
    ball_mm: float
    pitch_mm: float
    angle_deg: float = 0
    rpm: float
    watch_mm_s: float = 4.5
    act_mm_s: float = 7.1


class SamplesIn(Shape):
    """One measurement. `at` is now when left out, `rpm` the machine's usual speed."""

    samples: list[float] = Field(max_length=262_144)
    rate: float
    rpm: float | None = None
    temperature: float | None = Field(None, ge=-50, le=300)
    at: datetime | None = None


class CsvIn(Shape):
    text: str
    rate: float | None = None
    rpm: float | None = None
    temperature: float | None = Field(None, ge=-50, le=300)
    at: datetime | None = None


class ServiceIn(Shape):
    on: date
    found: Literal["outer", "inner", "ball", "none", "unknown"]
    note: str = Field("", max_length=1000)
    failed: bool = False


class UserIn(Shape):
    email: str = Field(max_length=200)
    name: str = Field(max_length=100)
    role: Literal["engineer", "viewer"]
    password: str = Field("", max_length=200)
    active: bool = True


class NameIn(Shape):
    name: str


class AlertOut(Shape):
    id: int
    machine_id: int
    code: str
    name: str
    state: str
    defect: str | None
    low: float | None
    high: float | None
    at: datetime
    seen_by: str | None
    ended_at: datetime | None


class MachineRow(Shape):
    id: int
    code: str
    name: str
    place: str
    bearing: str
    balls: int
    rpm: float
    state: str
    defect: str | None
    low: float | None
    middle: float | None
    high: float | None
    measured_at: datetime | None
    velocity: float | None
    trend: list[float]


class Point(Shape):
    id: int
    at: datetime
    velocity: float
    impacts: float
    kurtosis: float
    temperature: float | None
    state: str
    low: float | None
    middle: float | None
    high: float | None
    signal: bool


class ServiceOut(Shape):
    id: int
    on: date
    by: str
    found: str
    note: str
    said: str | None
    said_state: str
    failed: bool


class MachineOut(Shape):
    row: MachineRow
    ball_mm: float
    pitch_mm: float
    angle_deg: float
    watch_mm_s: float
    act_mm_s: float
    since: datetime
    frequencies: dict[str, float]
    points: list[Point]
    reasons: list[dict]
    services: list[ServiceOut]


class UserOut(Shape):
    id: int
    email: str
    name: str
    role: str
    active: bool


class KeyOut(Shape):
    id: int
    name: str
    start: str
    made_at: datetime
    used_at: datetime | None
    revoked: bool


class PassOn:
    """Hands urgent alerts to Asset Care, which turns them into fault reports. Tries again until it has worked."""

    def __init__(self, db: Database, url: str, key: str) -> None:
        self._db, self._url, self._key, self._stop = db, url.rstrip("/"), key, Event()

    def start(self) -> None:
        Thread(target=self._run, name="pass-on", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.wait(20):
            try:
                self.round(httpx.Client(timeout=10))
            except Exception:
                log.exception("Passing alerts on failed. Trying again.")

    def round(self, client: httpx.Client) -> int:
        done = 0
        with client, self._db.session() as s:
            for alert, machine in s.execute(
                select(Alert, Machine).join(Machine, Machine.id == Alert.machine_id).where(Alert.passed_on.is_(False))
            ).all():
                part = {"outer": "outer race", "inner": "inner race", "ball": "rolling element"}.get(alert.defect or "", "bearing")
                left = f", about {alert.low:.0f} to {alert.high:.0f} days left" if alert.low is not None and alert.high is not None else ""
                reply = client.post(
                    f"{self._url}/api/v1/assets/{machine.code}/faults",
                    headers={"Authorization": f"Bearer {self._key}"},
                    json={"text": f"Bearing Watch: damage on the {part}{left}. Vibration {machine.state}.", "stopsMachine": False},
                )
                # 404 and 422 mean that this one will never be taken. Anything else is worth another try.
                if reply.is_success or reply.status_code in (404, 422):
                    alert.passed_on = True
                    done += reply.is_success
                    if not reply.is_success:
                        log.warning("Asset Care did not take the alert for %s: %s", machine.code, reply.status_code)
        return done


def text(value: str, most: int, code: str) -> str:
    value = value.strip()
    if not 0 < len(value) <= most:
        raise RuleError(code, most)
    return value


def create_app(database_url: str | None = None, *, with_demo: bool | None = None, model: Model | None = None, strict: int = 20) -> FastAPI:
    db = Database(database_url or default_url())
    is_demo = with_demo if with_demo is not None else os.environ.get("DEMO", "true").lower() == "true"
    judge = model or train()
    care = os.environ.get("ASSET_CARE_URL"), os.environ.get("ASSET_CARE_KEY")
    passer = PassOn(db, care[0], care[1]) if care[0] and care[1] else None
    tries = auth.Limit(strict)

    @asynccontextmanager
    async def life(_: FastAPI):  # type: ignore[no-untyped-def]
        db.migrate()
        if is_demo:
            demo.fill(db, judge)
        else:
            _first_user(db)
        if passer:
            passer.start()
        yield
        if passer:
            passer.stop()
        db.engine.dispose()

    app = FastAPI(
        title="Bearing Watch", version="1.0.0", lifespan=life, docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None
    )
    app.state.db, app.state.passer = db, passer

    def session() -> Iterator[Session]:
        with db.session() as s:
            yield s

    Db = Annotated[Session, Depends(session, scope="function")]

    def signed_in(s: Db, bearing_watch: Annotated[str | None, Cookie()] = None) -> User:
        user = auth.who(s, bearing_watch)
        if user is None:
            raise RuleError("signedOut", status=401)
        return user

    def engineer(user: Annotated[User, Depends(signed_in)]) -> User:
        if user.role != "engineer":
            raise RuleError("forbidden", status=403)
        return user

    Someone, Engineer = Annotated[User, Depends(signed_in)], Annotated[User, Depends(engineer)]

    def cookie(response: Response, request: Request, token: str) -> None:
        response.set_cookie(
            auth.COOKIE, token, max_age=int(auth.LASTS.total_seconds()), httponly=True, samesite="lax", secure=request.url.scheme == "https"
        )

    api = APIRouter(prefix="/api")

    @api.get("/status")
    def status() -> dict:
        return {"demo": is_demo}

    @api.post("/auth/login")
    def login(body: LoginIn, s: Db, request: Request, response: Response) -> Me:
        tries.check(request.client.host if request.client else "")
        user, token = auth.sign_in(s, body.email, body.password)
        cookie(response, request, token)
        return Me.model_validate(user)

    @api.post("/auth/logout", status_code=204)
    def logout(s: Db, response: Response, bearing_watch: Annotated[str | None, Cookie()] = None) -> None:
        auth.sign_out(s, token=bearing_watch)
        response.delete_cookie(auth.COOKIE)

    @api.get("/auth/me")
    def me(s: Db, bearing_watch: Annotated[str | None, Cookie()] = None) -> Me | None:
        user = auth.who(s, bearing_watch)
        return Me.model_validate(user) if user else None

    @api.post("/auth/password", status_code=204)
    def password(body: PasswordIn, user: Someone, s: Db, request: Request, response: Response) -> None:
        tries.check(request.client.host if request.client else "")
        if is_demo and user.email in demo.SHARED:
            raise RuleError("user.demo")
        if not auth.matches(body.current, user.password):
            raise RuleError("user.current")
        user.password = auth.hash_password(body.next)
        auth.sign_out(s, user=user)
        cookie(response, request, auth.open_login(s, user))

    @api.get("/machines")
    def machines(_: Someone, s: Db) -> list[MachineRow]:
        rows = [_row(s, m) for m in s.scalars(select(Machine))]
        return sorted(rows, key=lambda r: (-watch.RANK[r.state], r.middle if r.middle is not None else 99, r.code))

    @api.get("/bearings")
    def bearings(_: Someone) -> list[dict]:
        return [
            {"name": name, "balls": b.balls, "ballMm": b.ball_mm, "pitchMm": b.pitch_mm, "angleDeg": b.angle_deg}
            for name, b in CATALOGUE.items()
        ]

    def check(body: MachineIn) -> dict:
        values = body.model_dump()
        values["code"], values["name"] = text(body.code, 40, "machine.code").upper(), text(body.name, 100, "machine.name")
        # The code is part of the address that sensors send to.
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]*", values["code"]):
            raise RuleError("machine.codeLetters")
        try:
            Bearing(body.balls, body.ball_mm, body.pitch_mm, body.angle_deg)
        except ValueError as e:
            raise RuleError("machine.bearing") from e
        if not 60 <= body.rpm <= 30_000:
            raise RuleError("machine.rpm")
        if not 0 < body.watch_mm_s < body.act_mm_s <= 100:
            raise RuleError("machine.limits")
        return values

    @api.post("/machines")
    def add_machine(body: MachineIn, _: Engineer, s: Db) -> int:
        machine = Machine(**check(body), since=datetime(2000, 1, 1, tzinfo=UTC))
        s.add(machine)
        try:
            s.flush()
        except IntegrityError as e:
            raise RuleError("machine.taken") from e
        return machine.id

    def find(s: Session, machine_id: int) -> Machine:
        machine = s.get(Machine, machine_id)
        if machine is None:
            raise missing("machine")
        return machine

    @api.get("/machines/{machine_id}")
    def machine(machine_id: int, _: Someone, s: Db) -> MachineOut:
        m = find(s, machine_id)
        rows = watch.current(s, m)
        kept = set(s.scalars(select(Measurement.id).where(Measurement.machine_id == m.id, Measurement.signal.is_not(None))))
        return MachineOut(
            row=_row(s, m),
            ball_mm=m.ball_mm,
            pitch_mm=m.pitch_mm,
            angle_deg=m.angle_deg,
            watch_mm_s=m.watch_mm_s,
            act_mm_s=m.act_mm_s,
            since=m.since,
            frequencies=watch.bearing_of(m).frequencies(m.rpm),
            points=[
                Point(
                    id=r.id,
                    at=r.at,
                    velocity=r.velocity,
                    impacts=r.impacts,
                    kurtosis=r.kurtosis,
                    temperature=r.temperature,
                    state=r.state,
                    low=r.low,
                    middle=r.middle,
                    high=r.high,
                    signal=r.id in kept,
                )
                for r in rows[-400:]
            ],
            reasons=watch.reasons(rows),
            services=[
                ServiceOut.model_validate(x)
                for x in s.scalars(select(Service).where(Service.machine_id == m.id).order_by(Service.on.desc()))
            ],
        )

    @api.put("/machines/{machine_id}")
    def change_machine(machine_id: int, body: MachineIn, _: Engineer, s: Db) -> int:
        m = find(s, machine_id)
        values = check(body)
        values.pop("code")
        shape = ("balls", "ball_mm", "pitch_mm", "angle_deg")
        if any(getattr(m, k) != values[k] for k in shape) and s.scalar(
            select(func.count(Measurement.id)).where(Measurement.machine_id == m.id)
        ):
            raise RuleError("machine.measured")
        for key, value in values.items():
            setattr(m, key, value)
        watch.judge(s, judge, m)
        return m.id

    @api.get("/machines/{machine_id}/readings/{reading_id}")
    def reading(machine_id: int, reading_id: int, _: Someone, s: Db) -> dict:
        return watch.spectra(s, find(s, machine_id), reading_id)

    @api.post("/machines/{machine_id}/readings")
    def upload(machine_id: int, body: CsvIn, _: Engineer, s: Db) -> dict:
        samples, rate = read_csv(body.text, body.rate)
        row = watch.take_in(
            s, judge, find(s, machine_id), samples, rate, body.rpm, body.temperature, body.at or datetime.now(UTC), passer is not None
        )
        return {"id": row.id, "state": row.state, "samples": len(samples), "rate": rate}

    @api.post("/machines/{machine_id}/services")
    def service(machine_id: int, body: ServiceIn, user: Engineer, s: Db) -> int:
        row = watch.replace(s, judge, find(s, machine_id), user.name, body.on, body.found, body.note.strip(), body.failed)
        s.flush()
        return row.id

    @api.get("/alerts")
    def alerts(_: Someone, s: Db) -> list[AlertOut]:
        rows = s.execute(
            select(Alert, Machine)
            .join(Machine, Machine.id == Alert.machine_id)
            .order_by(Alert.ended_at.is_not(None), Alert.at.desc())
            .limit(200)
        ).all()
        return [
            AlertOut(
                id=a.id,
                machine_id=m.id,
                code=m.code,
                name=m.name,
                state=a.state,
                defect=a.defect,
                low=a.low,
                high=a.high,
                at=a.at,
                seen_by=a.seen_by,
                ended_at=a.ended_at,
            )
            for a, m in rows
        ]

    @api.post("/alerts/{alert_id}/seen", status_code=204)
    def seen(alert_id: int, user: Engineer, s: Db) -> None:
        alert = s.get(Alert, alert_id)
        if alert is None:
            raise missing("alert")
        if alert.seen_by is None:
            alert.seen_by, alert.seen_at = user.name, datetime.now(UTC)

    @api.get("/model")
    def model_report(_: Someone, s: Db) -> dict:
        return {"report": json.loads(REPORT.read_text()), "here": watch.track_record(s)}

    @api.get("/users")
    def users(_: Engineer, s: Db) -> list[UserOut]:
        return [UserOut.model_validate(u) for u in s.scalars(select(User).order_by(User.name))]

    @api.post("/users")
    def add_user(body: UserIn, _: Engineer, s: Db) -> int:
        email = body.email.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise RuleError("user.email")
        user = User(email=email, name=text(body.name, 100, "user.name"), role=body.role, password=auth.hash_password(body.password))
        s.add(user)
        try:
            s.flush()
        except IntegrityError as e:
            raise RuleError("user.taken") from e
        return user.id

    @api.put("/users/{user_id}")
    def change_user(user_id: int, body: UserIn, me: Engineer, s: Db) -> int:
        user = s.get(User, user_id)
        if user is None:
            raise missing("user")
        if is_demo and user.email in demo.SHARED:
            raise RuleError("user.demo")
        if user.id == me.id and (body.role != "engineer" or not body.active):
            raise RuleError("user.self")
        if body.password or not body.active or body.role != user.role:
            auth.sign_out(s, user=user)
        user.name, user.role, user.active = text(body.name, 100, "user.name"), body.role, body.active
        if body.password:
            user.password = auth.hash_password(body.password)
        return user.id

    @api.get("/keys")
    def keys(_: Engineer, s: Db) -> list[KeyOut]:
        return [KeyOut.model_validate(k) for k in s.scalars(select(ApiKey).order_by(ApiKey.made_at.desc()))]

    @api.post("/keys")
    def add_key(body: NameIn, _: Engineer, s: Db) -> dict:
        key, secret = auth.make_key(s, text(body.name, 100, "key.name"))
        return {"id": key.id, "secret": secret}

    @api.post("/keys/{key_id}/revoke", status_code=204)
    def revoke(key_id: int, _: Engineer, s: Db) -> None:
        key = s.get(ApiKey, key_id)
        if key is None:
            raise missing("key")
        key.revoked = True

    @api.post("/v1/machines/{code}/readings", tags=["sensors"], summary="Send one measurement")
    def send(code: str, body: SamplesIn, s: Db, authorization: Annotated[str | None, Header()] = None) -> dict:
        auth.key_owner(s, authorization)
        m = s.scalar(select(Machine).where(Machine.code == code.upper()))
        if m is None:
            raise missing("machine")
        at = body.at or datetime.now(UTC)
        row = watch.take_in(
            s,
            judge,
            m,
            body.samples,
            body.rate,
            body.rpm,
            body.temperature,
            at if at.tzinfo else at.replace(tzinfo=UTC),
            passer is not None,
        )
        return {"state": row.state, "defect": row.defect, "daysLeft": [row.low, row.high] if row.low is not None else None}

    app.include_router(api)

    @app.get("/health")
    def health(s: Db) -> str:
        s.scalar(select(func.count(User.id)))
        return "ok"

    @app.middleware("http")
    async def guard(request: Request, call_next):  # type: ignore[no-untyped-def]
        if request.method in ("POST", "PUT", "DELETE"):
            # Another website can make a browser send a request here, but not with this content type.
            if not request.headers.get("content-type", "").startswith("application/json"):
                return JSONResponse({"code": "contentType", "values": []}, 415)
            if int(request.headers.get("content-length") or LARGEST + 1) > LARGEST:
                return JSONResponse({"code": "reading.large", "values": [str(LARGEST // 1024 // 1024)]}, 413)
        response = await call_next(request)
        headers = response.headers
        headers["X-Content-Type-Options"], headers["X-Frame-Options"], headers["Referrer-Policy"] = "nosniff", "DENY", "no-referrer"
        if request.url.path != "/api/docs":
            headers["Content-Security-Policy"] = CONTENT_POLICY
        headers.setdefault(
            "Cache-Control", "public, max-age=31536000, immutable" if request.url.path.startswith("/assets/") else "no-cache"
        )
        return response

    @app.exception_handler(RuleError)
    async def rule(_: Request, e: RuleError) -> JSONResponse:
        return JSONResponse({"code": e.code, "values": e.values}, e.status)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, e: RequestValidationError) -> JSONResponse:
        first = e.errors()[0]
        return JSONResponse({"code": "input", "values": [str(first["loc"][-1]), first["msg"]]}, 422)

    @app.api_route("/api/{_rest:path}", methods=["GET", "POST", "PUT", "DELETE"], include_in_schema=False)
    def unknown(_rest: str) -> None:
        raise missing("page")

    @app.get("/{path:path}", include_in_schema=False)
    def page(path: str) -> Response:
        file = (WEB / path).resolve()
        if path and file.is_relative_to(WEB.resolve()) and file.is_file():
            return FileResponse(file)
        if (WEB / "index.html").is_file():
            return FileResponse(WEB / "index.html")
        return JSONResponse({"code": "The pages are not built. Run npm run build in the web folder."}, 404)

    return app


def _row(s: Session, m: Machine) -> MachineRow:
    recent = list(
        s.scalars(
            select(Measurement).where(Measurement.machine_id == m.id, Measurement.at >= m.since).order_by(Measurement.at.desc()).limit(40)
        )
    )
    last = recent[0] if recent else None
    return MachineRow(
        id=m.id,
        code=m.code,
        name=m.name,
        place=m.place,
        bearing=m.bearing,
        balls=m.balls,
        rpm=m.rpm,
        state=m.state,
        defect=last.defect if last else None,
        low=last.low if last else None,
        middle=last.middle if last else None,
        high=last.high if last else None,
        measured_at=last.at if last else None,
        velocity=last.velocity if last else None,
        trend=[round(r.impacts, 3) for r in reversed(recent)],
    )


def read_csv(content: str, rate: float | None) -> tuple[np.ndarray, float]:
    """One column of acceleration, or two with the time in seconds first. A heading line is allowed."""
    lines = [line for line in content.replace(";", ",").replace("\t", ",").splitlines() if line.strip()]
    rows = []
    for number, line in enumerate(lines):
        try:
            rows.append([float(cell) for cell in line.split(",") if cell.strip()])
        except ValueError as e:
            if number > 0:
                raise RuleError("reading.line", number + 1) from e
    if len(rows) < 2 or len({len(r) for r in rows}) != 1 or len(rows[0]) not in (1, 2):
        raise RuleError("reading.csv")
    table = np.array(rows)
    if table.shape[1] == 2:
        gaps = np.diff(table[:, 0])
        if (gaps <= 0).any() or np.ptp(gaps) > 0.05 * np.median(gaps):
            raise RuleError("reading.time")
        rate = float(1 / np.median(gaps))
    if not rate:
        raise RuleError("reading.rate")
    return table[:, -1], rate


def _first_user(db: Database) -> None:
    email, password = os.environ.get("ADMIN_EMAIL"), os.environ.get("ADMIN_PASSWORD")
    if not email or not password:
        return
    with db.session() as s:
        if not s.scalar(select(User)):
            s.add(User(email=email.strip().lower(), name="Engineer", role="engineer", password=auth.hash_password(password)))
