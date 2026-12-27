"""FastAPI entry point: builds the app and mounts every module's router.

OpenAPI docs are served at /docs (required by the brief).
"""

from fastapi import FastAPI

from app.eval.router import router as eval_router
from app.orders.router import router as orders_router
from app.payments.router import router as payments_router
from app.riders.router import router as riders_router
from app.support.router import router as support_router
from app.tracking.router import router as tracking_router
from app.auth.router import router as auth_router
from app.errors import add_error_handlers

app = FastAPI(title="Tomato Live", version="0.1.0")

# : one consistent error format for every error (M1):
app = FastAPI(title="Tomato Live", version="0.1.0")
add_error_handlers(app)


app.include_router(orders_router)
app.include_router(tracking_router)
app.include_router(riders_router)
app.include_router(payments_router)
app.include_router(support_router)
app.include_router(eval_router)
app.include_router(auth_router)


@app.get("/health", tags=["health"])
def health():
    return {"status": "ok"}
