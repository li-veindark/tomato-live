import jwt
from fastapi import Depends
from fastapi.security import HTTPBearer
from app.db import get_db
from app.models import User
from sqlalchemy import select
from fastapi import HTTPException
from app.auth.security import decode_token

bearer = HTTPBearer(auto_error=False)


def get_current_user(credentials=Depends(bearer), db=Depends(get_db)):
    # 1. No token? Error
    if(credentials is None):
        raise HTTPException(status_code=401, detail="No token found.")

    # 2. Decode it. Bad signature or expired? Error
    try:
        data = decode_token(credentials.credentials)
    except jwt.InvalidTokenError:
        raise HTTPException( status_code=401, detail="Invalid or expired token")

    # 3. Find the user by the id in "sub". Not found? Error
    
    user = db.execute(select(User).where(User.id == int(data['sub']))).scalar_one_or_none()
    if(user is None):
        raise HTTPException(status_code=401, detail="User not found")

    # 4. Return the user
    return user
    


def require_role(*roles):
    def check(user=Depends(get_current_user)):
        if user.user_role.value not in roles:
            raise HTTPException(status_code=403, detail="You are not allowed to do this")
        return user
    return check