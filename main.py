import os
import inspect
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.database import init_db
from pos import pos_enabled, register_pos
from app.routes.auth_routes import router as auth_router
from app.routes.bill_routes import router as bills_router
from app.routes.branding_routes import router as branding_router
from app import branding


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    if pos_enabled():
        from pos.database import init_db as init_pos_db

        await init_pos_db()
    yield


app = FastAPI(
    title="Bills Admin Dashboard",
    description="Admin dashboard to manage masked billing records",
    version="1.0.0",
    lifespan=lifespan,
)
# The old built-in fallback: public in the repo, so a cookie signed with it could be forged (BPS-340).
PUBLIC_SECRETS = {"dev-only-change-me"}


def session_secret() -> str:
    """The key that signs session cookies. BPS refuses to start without its own: a fallback written in the code is
    public, and anyone could sign an admin session with it (BPS-340, DEC-125)."""
    secret = os.getenv("SESSION_SECRET", "").strip()
    if not secret or secret in PUBLIC_SECRETS:
        raise RuntimeError(
            "SESSION_SECRET is not set. scripts/run_local.sh creates one in ~/bps-data/.env; anywhere else, set it to "
            "a long random value: python -c \"import secrets; print(secrets.token_hex(32))\""
        )
    return secret


_behind_https = os.getenv("BEHIND_HTTPS", "").strip().lower() in ("1", "true", "yes")
session_kwargs = {
    "secret_key": session_secret(),
    "same_site": "lax",
}
# Backward-compatible: older Starlette may not support `https_only`.
if "https_only" in inspect.signature(SessionMiddleware.__init__).parameters:
    session_kwargs["https_only"] = _behind_https

app.add_middleware(SessionMiddleware, **session_kwargs)

app.mount("/static", StaticFiles(directory="app/static"), name="static")
app.include_router(auth_router)
app.include_router(bills_router)
app.include_router(branding_router)
# Shop register (pos/): on where POS_ENABLED=1 (run_local.sh on the shop computer, and the online demo).
if pos_enabled():
    register_pos(app)


@app.get("/favicon.ico", include_in_schema=False)
async def favicon() -> RedirectResponse:
    # Browsers request /favicon.ico by default; send them the shop's logo, or its initial mark.
    return RedirectResponse(url=branding.icon_url(), status_code=307)


@app.get("/", include_in_schema=False)
async def root(request: Request):
    if request.session.get("user_id"):
        return RedirectResponse(url="/dashboard")
    return RedirectResponse(url="/auth/signin")


@app.get("/health")
async def health_check():
    return {"status": "ok"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
