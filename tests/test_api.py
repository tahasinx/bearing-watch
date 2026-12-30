from datetime import UTC, datetime, timedelta

import httpx

from bearing_watch.app import PassOn, read_csv
from bearing_watch.errors import RuleError
from bearing_watch.fleet import RATE, Life, measure

NOW = datetime.now(UTC)
SOUND = {
    "code": "tst-1",
    "name": "Test fan",
    "place": "Hall",
    "bearing": "6205",
    "balls": 9,
    "ballMm": 7.94,
    "pitchMm": 39.04,
    "angleDeg": 0,
    "rpm": 1480,
}


def code(reply) -> str:
    return reply.json()["code"]


def test_the_fleet_shows_the_worst_first(web):
    rows = web("viewer").get("/api/machines").json()
    assert [r["code"] for r in rows] == ["FAN-03", "PMP-11", "PMP-12"]
    assert rows[0]["state"] == "act" and rows[0]["defect"] == "outer" and rows[0]["low"] < 10
    assert rows[1]["defect"] == "inner"
    assert rows[2]["state"] == "good" and rows[2]["defect"] is None


def test_a_viewer_looks_and_changes_nothing(web):
    viewer = web("viewer")
    machine = viewer.get("/api/machines").json()[0]["id"]
    detail = viewer.get(f"/api/machines/{machine}").json()
    assert len(detail["points"]) == 76 and detail["reasons"][0]["times"] > 2
    last = detail["points"][-1]
    assert last["signal"] and not detail["points"][0]["signal"]
    picture = viewer.get(f"/api/machines/{machine}/readings/{last['id']}").json()
    # The highest line of the envelope is the outer race or one of its harmonics.
    peak = max(picture["envelope"], key=lambda p: p[1])[0]
    assert min(abs(peak - n * picture["frequencies"]["outer"]) for n in (1, 2, 3)) < 6
    assert code(viewer.get(f"/api/machines/{machine}/readings/{detail['points'][0]['id']}")) == "reading.gone"
    for call in (
        viewer.post("/api/machines", json=SOUND),
        viewer.get("/api/users"),
        viewer.get("/api/keys"),
        viewer.post(f"/api/machines/{machine}/services", json={"on": "2026-01-01", "found": "outer"}),
        viewer.post("/api/alerts/1/seen", json={}),
    ):
        assert call.status_code == 403
    assert web().get("/api/machines").status_code == 401


def test_a_sensor_sends_and_the_app_warns(web, rng):
    engineer = web("engineer")
    machine = engineer.post("/api/machines", json=SOUND).json()
    assert code(engineer.post("/api/machines", json=SOUND)) == "machine.taken"
    secret = engineer.post("/api/keys", json={"name": "Hall"}).json()["secret"]
    sensor, headers = web(), {"Authorization": f"Bearer {secret}"}
    life = Life("6205", 1480, "outer", 14, 30, 1.0, 0.4, 3300, 0.04, 30, 2.5)
    answers = []
    for day in range(30):
        signal, rpm, warm = measure(life, day, rng)
        body = {
            "samples": signal.round(4).tolist(),
            "rate": RATE,
            "rpm": rpm,
            "temperature": warm,
            "at": (NOW - timedelta(days=30 - day)).isoformat(),
        }
        reply = sensor.post("/api/v1/machines/tst-1/readings", json=body, headers=headers)
        assert reply.status_code == 200, reply.text
        answers.append(reply.json())
    assert answers[5]["state"] == "new" and answers[12]["state"] == "good"
    assert answers[-1]["state"] == "act" and answers[-1]["defect"] == "outer" and answers[-1]["daysLeft"][0] < 5
    assert code(sensor.post("/api/v1/machines/tst-1/readings", json=body, headers=headers)) == "reading.twice"
    assert sensor.post("/api/v1/machines/tst-1/readings", json=body).status_code == 401
    assert sensor.post("/api/v1/machines/nope/readings", json=body, headers=headers).status_code == 404
    assert (
        code(sensor.post("/api/v1/machines/tst-1/readings", json=body | {"at": (NOW + timedelta(days=1)).isoformat()}, headers=headers))
        == "reading.future"
    )
    # A key opens nothing else.
    assert sensor.get("/api/machines", headers=headers).status_code == 401

    alert = next(a for a in engineer.get("/api/alerts").json() if a["machineId"] == machine and a["endedAt"] is None)
    assert alert["state"] == "act"
    assert engineer.post(f"/api/alerts/{alert['id']}/seen", json={}).status_code == 204
    assert engineer.get("/api/alerts").json()[0]["seenBy"] == "Mira Lind" or any(
        a["seenBy"] == "Mira Lind" for a in engineer.get("/api/alerts").json()
    )

    # The bearing is changed. The new one starts from nothing, and the verdict is held against what was found.
    today = NOW.date().isoformat()
    assert engineer.post(f"/api/machines/{machine}/services", json={"on": today, "found": "outer", "note": "Pitted"}).status_code == 200
    detail = engineer.get(f"/api/machines/{machine}").json()
    assert detail["row"]["state"] == "new" and detail["points"] == [] and detail["services"][0]["said"] == "outer"
    here = engineer.get("/api/model").json()["here"]
    assert here["opened"] == 1 and here["defect_right"] == 1 and here["warned"] == 1
    assert all(a["endedAt"] for a in engineer.get("/api/alerts").json() if a["machineId"] == machine)
    assert code(sensor.post("/api/v1/machines/tst-1/readings", json=body, headers=headers)) == "reading.old"
    engineer.post(f"/api/keys/{engineer.get('/api/keys').json()[0]['id']}/revoke", json={})
    assert sensor.post("/api/v1/machines/tst-1/readings", json=body, headers=headers).status_code == 401


def test_files_are_read_with_or_without_time(web, rng):
    signal = measure(Life("6205", 1480, "outer", 14, 30, 1.0, 0.4, 3300, 0.04, 30, 2.5), 3, rng)[0]
    one, rate = read_csv("acceleration\n" + "\n".join(f"{v:.4f}" for v in signal), RATE)
    two, found = read_csv("time;a\n" + "\n".join(f"{i / RATE:.7f};{v:.4f}" for i, v in enumerate(signal)), None)
    assert len(one) == len(two) == 8192 and rate == RATE and abs(found - RATE) < 20
    for text, expected in (
        ("", "reading.csv"),
        ("1\nx\n3", "reading.line"),
        ("0,1\n0,2\n0.1,3", "reading.time"),
        ("1\n2\n3", "reading.rate"),
        ("1,2,3\n4,5,6", "reading.csv"),
    ):
        try:
            read_csv(text, None)
        except RuleError as e:
            assert e.code == expected
        else:
            raise AssertionError(text)
    engineer = web("engineer")
    machine = engineer.post("/api/machines", json=SOUND).json()
    text = "\n".join(f"{v:.4f}" for v in signal)
    assert engineer.post(f"/api/machines/{machine}/readings", json={"text": text, "rate": RATE}).json()["state"] == "new"
    assert code(engineer.post(f"/api/machines/{machine}/readings", json={"text": "1\n2\n3", "rate": RATE})) == "reading.signal"


def test_nonsense_machines_are_refused(web):
    engineer = web("engineer")
    for change, expected in (
        ({"ballMm": 50}, "machine.bearing"),
        ({"rpm": 5}, "machine.rpm"),
        ({"watchMmS": 8}, "machine.limits"),
        ({"code": "a/b"}, "machine.codeLetters"),
        ({"name": " "}, "machine.name"),
    ):
        assert code(engineer.post("/api/machines", json=SOUND | change)) == expected
    known = engineer.get("/api/machines").json()[0]
    detail = engineer.get(f"/api/machines/{known['id']}").json()
    body = {
        "code": known["code"],
        "name": "New name",
        "bearing": known["bearing"],
        "balls": known["balls"],
        "ballMm": detail["ballMm"],
        "pitchMm": detail["pitchMm"],
        "angleDeg": detail["angleDeg"],
        "rpm": known["rpm"],
    }
    assert engineer.put(f"/api/machines/{known['id']}", json=body).status_code == 200
    # Other geometry would make every earlier measurement mean something else.
    assert code(engineer.put(f"/api/machines/{known['id']}", json=body | {"balls": 11})) == "machine.measured"


def test_accounts(web):
    engineer = web("engineer")
    new = {"email": "New@Mill.test", "name": "New", "role": "viewer", "password": "long enough 1"}
    made = engineer.post("/api/users", json=new).json()
    assert code(engineer.post("/api/users", json=new)) == "user.taken"
    assert code(engineer.post("/api/users", json=new | {"email": "x", "password": "long enough 1"})) == "user.email"
    assert code(engineer.post("/api/users", json=new | {"email": "y@mill.test", "password": "short"})) == "user.password"
    person = web()
    assert code(person.post("/api/auth/login", json={"email": "new@mill.test", "password": "wrong"})) == "login.wrong"
    assert person.post("/api/auth/login", json={"email": "new@mill.test", "password": "long enough 1"}).status_code == 200
    assert person.post("/api/auth/password", json={"current": "long enough 1", "next": "even longer 2"}).status_code == 204
    assert person.get("/api/machines").status_code == 200
    engineer.put(f"/api/users/{made}", json=new | {"password": "", "active": False})
    assert person.get("/api/machines").status_code == 401
    assert code(web("viewer").post("/api/auth/password", json={"current": "bearing-demo", "next": "even longer 2"})) == "user.demo"


def test_requests_from_other_websites_are_refused(web):
    engineer = web("engineer")
    assert (
        engineer.post("/api/auth/logout", content="a=b", headers={"Content-Type": "application/x-www-form-urlencoded"}).status_code == 415
    )
    assert (
        engineer.post("/api/machines", content="{}", headers={"Content-Type": "application/json", "Content-Length": "99999999"}).status_code
        == 413
    )


def test_urgent_alerts_go_to_asset_care_once(web):
    client = web("engineer")
    db = client.app.state.db
    from sqlalchemy import update

    from bearing_watch.db import Alert

    with db.session() as s:
        s.execute(update(Alert).where(Alert.state == "act").values(passed_on=False))
    seen, answer = [], [500]

    def care(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, request.headers["Authorization"], request.read().decode()))
        return httpx.Response(answer[0])

    passer = PassOn(db, "http://care.test/", "ac_x")
    assert passer.round(httpx.Client(transport=httpx.MockTransport(care))) == 0
    answer[0] = 200
    assert passer.round(httpx.Client(transport=httpx.MockTransport(care))) >= 1
    count = len(seen)
    assert passer.round(httpx.Client(transport=httpx.MockTransport(care))) == 0 and len(seen) == count
    assert seen[-1][0].startswith("/api/v1/assets/") and "outer race" in str(seen) and seen[-1][1] == "Bearer ac_x"
