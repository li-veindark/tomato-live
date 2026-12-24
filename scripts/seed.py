from sqlalchemy import select

from app.auth.security import hash_password
from app.db import SessionLocal
from app.models import Restaurant, Rider, User

PASSWORD = "Test@1234"
USERS = [
    ("Test Customer", "customer@example.com", "CUSTOMER"),
    ("Test Restaurant", "restaurant@example.com", "RESTAURANT"),
    ("Test Rider", "rider@example.com", "RIDER"),
    ("Test Admin", "admin@example.com", "ADMIN"),
]

with SessionLocal() as db:
    for name, email, role in USERS:
        if db.scalar(select(User).where(User.email == email)):
            continue  # already added
        user = User(
            name=name,
            email=email,
            password_hash=hash_password(PASSWORD),
            user_role=role,
        )
        db.add(user)
        db.flush()  # gives us user.id
        if role == "RIDER":
            db.add(Rider(user_id=user.id))
        if role == "RESTAURANT":
            db.add(Restaurant(user_id=user.id, lat=28.4595, lng=77.0266))
    db.commit()

print("Test users are ready")