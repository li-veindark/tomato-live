"""AI support endpoint. Path is exact from BRIEF.md."""

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.auth.dependencies import get_current_user
from app.db import get_db
from app.models import Order
from app.orders.schemas import DbId
from app.rate_limit import check_rate_limit
from app.support import service

router = APIRouter(prefix="/api/support", tags=["support"])

class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    order_id: DbId | None = None


@router.post("/ask")
def ask(body: AskRequest, user=Depends(get_current_user), db=Depends(get_db)):
    check_rate_limit("support", user.id, 10) 
    order_id = body.order_id
    if order_id is None:      # no ID given: use their newest order
        order_id = db.scalar(
            select(Order.id).where(Order.customer_id == user.id)
            .order_by(Order.id.desc()).limit(1)
        )
    if order_id is None:
        raise HTTPException(status_code=404, detail="You have no orders yet")
    return service.answer_question(db, user, order_id, body.question)
