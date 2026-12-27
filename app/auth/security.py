
from pwdlib import PasswordHash
import jwt
from datetime import datetime, timedelta, timezone
from app.config import get_settings

password_hasher = PasswordHash.recommended()

def hash_password(password: str) -> str:
    hashed_password = password_hasher.hash(password)
    return hashed_password
    

def verify_password(password: str, password_hash: str) -> bool:
    try:
        return password_hasher.verify(password, password_hash)
    except UnicodeEncodeError:
        return False


def create_token(user_id: int, role: str) -> str:
    user_data = {
        "sub" : str(user_id),
        "role" : role,
        "exp" : datetime.now(timezone.utc) + timedelta(hours=24),
    }

    token = jwt.encode(user_data, get_settings().jwt_secret, algorithm="HS256")
    return token
    

def decode_token(token: str) -> dict:
    data = jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])
    return data
    