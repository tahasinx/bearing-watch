import os
from collections.abc import Callable, Iterator

import numpy as np
import pytest
from fastapi.testclient import TestClient

from bearing_watch import demo
from bearing_watch.app import create_app
from bearing_watch.model import Model, train


@pytest.fixture(scope="session")
def model() -> Model:
    return train()


@pytest.fixture
def rng() -> np.random.Generator:
    return np.random.default_rng(7)


def database(tmp_path) -> str:
    """SQLite, or the PostgreSQL server named in TEST_DATABASE_URL, emptied before each test."""
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        return f"sqlite:///{tmp_path}/test.db"
    from sqlalchemy import create_engine, text

    engine = create_engine(url)
    with engine.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))
    engine.dispose()
    return url


@pytest.fixture
def web(tmp_path, model: Model, monkeypatch) -> Iterator[Callable[[str], TestClient]]:
    monkeypatch.setattr(demo, "PLANT", demo.PLANT[:3])
    monkeypatch.setattr(demo, "OPENED", [])
    app = create_app(database(tmp_path), with_demo=True, model=model, strict=1000)
    with TestClient(app) as first:

        def enter(name: str = "") -> TestClient:
            client = TestClient(app)
            if name:
                assert client.post("/api/auth/login", json={"email": f"{name}@demo.test", "password": demo.PASSWORD}).status_code == 200
            return client

        yield enter
        first.close()
