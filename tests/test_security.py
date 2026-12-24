from datetime import datetime, timedelta, timezone

import jwt
import pytest

from app.auth.security import create_token, decode_token
from app.config import get_settings


def test_token_round_trip():
    data = decode_token(create_token(7, "RIDER"))
    assert data["sub"] == "7"          # create_token stores the id as a string
    assert data["role"] == "RIDER"
    assert "exp" in data


def test_tampered_token_is_rejected():
    token = create_token(7, "RIDER")
    with pytest.raises(jwt.InvalidTokenError):
        decode_token(token + "x")


def test_expired_token_is_rejected():
    expired = jwt.encode(
        {"sub": "7", "role": "RIDER", "exp": datetime.now(timezone.utc) - timedelta(seconds=1)},
        get_settings().jwt_secret,
        algorithm="HS256",
    )
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_token(expired)