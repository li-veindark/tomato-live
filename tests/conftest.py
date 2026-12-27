"""Test settings and the setup shared by the test files.

The settings are set before the app is imported, so no real secrets are needed.
"""

import os
import uuid

import pytest
import redis

# At least 32 bytes, or PyJWT warns (InsecureKeyLengthWarning, RFC 7518 3.2).
os.environ.setdefault("JWT_SECRET", "test-jwt-secret-at-least-32-bytes-long")
os.environ.setdefault("PAYMENT_WEBHOOK_SECRET", "whsec_aiopen_r2_test")

# These import the app, so they must come after the settings above
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, make_url, text  # noqa: E402
from sqlalchemy.exc import OperationalError  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.auth.security import create_token  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app import rate_limit  # noqa: E402
from app.models import Restaurant, Rider, Role, User  # noqa: E402
from app.riders import service  # noqa: E402


@pytest.fixture(scope="session")
def Session():
    """Create a temporary database with all tables, and drop it at the end."""
    url = make_url(get_settings().sqlalchemy_url)
    if url.host not in ("localhost", "127.0.0.1", "postgres"):
        pytest.skip("only runs against a local Postgres")

    name = f"tomato_test_{uuid.uuid4().hex[:8]}"
    # CREATE DATABASE cannot run inside a transaction, so use AUTOCOMMIT
    admin = create_engine(url, isolation_level="AUTOCOMMIT", connect_args={"connect_timeout": 3})
    try:
        with admin.connect() as conn:
            conn.execute(text(f"CREATE DATABASE {name}"))
    except OperationalError:
        pytest.skip("Postgres is not reachable")

    engine = create_engine(url.set(database=name), pool_size=20)
    try:
        Base.metadata.create_all(engine)
        yield sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
        admin.dispose()


@pytest.fixture(scope="session")
def client(Session):
    """The app, using the temporary database instead of the real one."""

    def test_db():
        with Session() as db:
            yield db

    app.dependency_overrides[get_db] = test_db
    # A crash becomes a 500 response, as it would on the live link
    yield TestClient(app, raise_server_exceptions=False)
    app.dependency_overrides.pop(get_db)


@pytest.fixture(autouse=True)
def own_rate_limits(monkeypatch):
    """Count each test's requests separately. Test users get the same ids in every run."""
    real, prefix = rate_limit.redis_client, f"test_{uuid.uuid4().hex[:8]}"

    class OwnKeys:
        def incr(self, key):
            return real.incr(f"{prefix}:{key}")

        def expire(self, key, seconds):
            return real.expire(f"{prefix}:{key}", seconds)

    monkeypatch.setattr(rate_limit, "redis_client", OwnKeys())


@pytest.fixture
def own_redis_keys(monkeypatch):
    """Use key names of our own, so real rider locations are never touched."""
    try:
        service.redis_client.ping()
    except redis.ConnectionError:
        pytest.skip("Redis is not reachable")

    prefix = f"test_{uuid.uuid4().hex[:8]}"
    monkeypatch.setattr(service, "LOCATIONS", f"{prefix}_location")
    monkeypatch.setattr(service, "LAST_SEEN", f"{prefix}_last_seen")
    yield
    service.redis_client.delete(service.LOCATIONS, service.LAST_SEEN)


@pytest.fixture
def new_user(Session):
    """Create a user, and return their id and login header."""

    def make(role="RIDER", capacity=2):
        with Session() as db:
            user = User(name=role, user_role=Role[role])
            db.add(user)
            db.flush()  # gives us user.id
            if role == "RIDER":
                db.add(Rider(user_id=user.id, capacity=capacity))
            if role == "RESTAURANT":
                db.add(Restaurant(user_id=user.id, lat=28.4595, lng=77.0266))
            db.commit()
            return user.id, {"Authorization": f"Bearer {create_token(user.id, role)}"}

    return make
