from datetime import timedelta

from fastapi import APIRouter, Request

from app.core.errors import AppError
from app.core.rate_limit import login_limiter
from app.core.security import create_access_token
from app.dependencies import AppSettings, CurrentUser, DbSession
from app.schemas import ErrorResponse, Token, UserCreate, UserLogin, UserRead
from app.services import auth_service

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post(
    "/register",
    response_model=UserRead,
    status_code=201,
    responses={409: {"model": ErrorResponse}},
)
def register(payload: UserCreate, db: DbSession) -> UserRead:
    user = auth_service.register_user(db, payload.email, payload.password)
    return UserRead.model_validate(user)


@router.post(
    "/login",
    response_model=Token,
    responses={401: {"model": ErrorResponse}, 429: {"model": ErrorResponse}},
)
def login(payload: UserLogin, request: Request, db: DbSession, settings: AppSettings) -> Token:
    login_limiter.max_failures = settings.login_max_failures
    login_limiter.window_seconds = settings.login_window_seconds
    key = f"{request.client.host if request.client else 'unknown'}|{payload.email.lower()}"
    wait = login_limiter.retry_after(key)
    if wait:
        raise AppError(
            429, "too_many_attempts",
            "Too many failed login attempts. Please wait a few minutes and try again.",
            headers={"Retry-After": str(wait)},
        )
    try:
        user = auth_service.authenticate_user(db, payload.email, payload.password)
    except AppError as exc:
        if exc.status_code == 401:
            login_limiter.record_failure(key)
        raise
    login_limiter.reset(key)
    expires = timedelta(minutes=settings.access_token_expire_minutes)
    token = create_access_token(
        str(user.id),
        secret_key=settings.secret_key,
        algorithm=settings.jwt_algorithm,
        expires_delta=expires,
    )
    return Token(access_token=token, expires_in=int(expires.total_seconds()))


@router.get("/me", response_model=UserRead, responses={401: {"model": ErrorResponse}})
def me(current_user: CurrentUser) -> UserRead:
    return UserRead.model_validate(current_user)
