from fastapi import Depends
from fastapi.security import HTTPBearer
from app.db import get_db

bearer = HTTPBearer(auto_error=False)


def get_current_user(credentials=Depends(bearer), db=Depends(get_db)):
    # 1. No token? Error
    # 2. Decode it. Bad signature or expired? Error
    # 3. Find the user by the id in "sub". Not found? Error
    # 4. Return the user
    ...


def require_role(*roles):
    def check(user=Depends(get_current_user)):
        # Role not in roles? Error
        # Otherwise return the user
        ...
    return check