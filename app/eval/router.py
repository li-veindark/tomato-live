"""Test hook used by the graders. Path and JSON shape is exact from BRIEF.md."""

import random
from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel, Field

from app.auth.security import create_token
from app.config import get_settings
from app.db import get_db
from app.models import Restaurant, Rider, Role, User
from app.riders.service import save_location

router = APIRouter(prefix="/api/eval", tags=["eval"])

class Near(BaseModel):
    lat: float = Field(ge=-85, le=85) # Redis GEO does not accept places closer to the poles
    lng: float = Field(ge=-180, le=180)

class ActorsRequest(BaseModel):
    riders: int = Field(default=0, ge=0, le=500)
    restaurants: int = Field(default=0, ge=0, le=500)
    customers: int = Field(default=0, ge=0, le=500)
    near: Near = Near(lat=28.4595, lng=77.0266)
    rider_capacity: int = Field(default=2, ge=1, le=100)

def random_place(near : Near) -> tuple[float, float]:
    lat = near.lat + random.uniform(-0.007, 0.007)
    lng = near.lng + random.uniform(-0.007, 0.007)
    return max(-85, min(85, lat)), max(-180, min(180, lng))

def create_users(db, count: int, role : Role) -> list[User]:
    users = [User(name=f"Test {role.value.title()}", user_role=role) for _ in range(count)]
    db.add_all(users)
    db.flush()
    return users



@router.post("/actors")
def create_actors(body:ActorsRequest, db=Depends(get_db)):

    if not get_settings().eval_enabled:
        raise HTTPException(status_code=404, detail="Not found")

    riders = create_users(db, body.riders, Role.RIDER)
    restaurants = create_users(db, body.restaurants, Role.RESTAURANT)
    customers = create_users(db, body.customers, Role.CUSTOMER)

    for user in riders:
        db.add(Rider(user_id=user.id, capacity=body.rider_capacity))

    for user in restaurants:
        lat, lng = random_place(body.near)
        db.add(Restaurant(user_id=user.id, lat=lat, lng=lng))

    db.commit()

    for user in riders:
        save_location(user.id, * random_place(body.near))

    def actor(user: User) -> dict:
        return {"id": user.id, "token": create_token(user.id, user.user_role.value)}

    return {
        "riders": [{**actor(user), "capacity": body.rider_capacity} for user in riders],
        "restaurants": [actor(user) for user in restaurants],
        "customers": [actor(user) for user in customers],
    }

   
    
