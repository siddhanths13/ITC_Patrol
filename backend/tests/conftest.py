import os

os.environ["GCG_DATABASE_URL"] = "sqlite://"  # in-memory, set before app import

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool

from app import db as db_module
from app.main import app
from app.reading.deps import get_reader
from app.reading.pipeline import BillReader


@pytest.fixture()
def client():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    db_module.Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)

    def override():
        with Session() as s:
            yield s

    app.dependency_overrides[db_module.get_db] = override
    app.dependency_overrides[db_module.get_session_factory] = lambda: Session
    # Never reach the real reading service from tests, whatever keys the developer has set.
    app.dependency_overrides[get_reader] = lambda: BillReader(vision=None)
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    engine.dispose()
