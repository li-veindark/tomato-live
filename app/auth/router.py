from fastapi import APIRouter, Depends
from pydantic import BaseModel, EmailStr
from app.db import get_db
from app.models import User
from sqlalchemy import select
from fastapi import HTTPException
from app.auth.security import create_token, verify_password
from app.auth.dependencies import get_current_user
from app.rate_limit import check_rate_limit

router = APIRouter(prefix="/api/auth", tags=["auth"])

class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UserOut(BaseModel):
    id: int
    name: str
    role: str

class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


@router.post("/login", response_model=LoginResponse)
def login(body: LoginRequest, db=Depends(get_db)):
    check_rate_limit("login", body.email.lower(), 10)
    # 1. Find the user
    user = db.execute(
        select(User).where(User.email == body.email)
    ).scalar_one_or_none()

    # 2. Stop if anything is wrong
    if (
        user is None
        or user.password_hash is None
        or not verify_password(body.password, user.password_hash)
    ):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    # 3. Create the token
    role = user.user_role.value
    token = create_token(user.id, role)

    # 4. Return the token and the user
    return LoginResponse(
        access_token=token,
        user=UserOut(id=user.id, name=user.name, role=role),
    )
    

@router.get("/me", response_model=UserOut)
def me(user=Depends(get_current_user)):
    return UserOut(
        id = user.id,
        name = user.name,
        role = user.user_role.value
    )