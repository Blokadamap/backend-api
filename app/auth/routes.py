from datetime import datetime, timedelta, timezone
from typing import Optional

import bcrypt
import jwt
from fastapi import APIRouter, Depends, HTTPException
from psycopg2.errors import UniqueViolation
from pydantic import BaseModel

from app.auth.decorators import admin_required, superadmin_required
from app.config import get_jwt_secret
from app.db import EDITOR, ROLES, SUPERADMIN, get_cursor

auth_router = APIRouter(tags=["auth"])


class AuthRequest(BaseModel):
    username: str
    password: str


class UserCreate(BaseModel):
    username: str
    password: str
    role: Optional[str] = EDITOR


class PasswordChange(BaseModel):
    current_password: str
    new_password: str


def _create_user(username: str, password: str, role: str):
    if role not in ROLES:
        raise HTTPException(status_code=422, detail=f"role must be one of {ROLES}")
    password_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
    try:
        with get_cursor() as cur:
            cur.execute(
                "INSERT INTO admin_users (username, password_hash, role) "
                "VALUES (%s, %s, %s) RETURNING id, username, role",
                (username, password_hash, role),
            )
            user = cur.fetchone()
    except UniqueViolation:
        raise HTTPException(status_code=409, detail="Username already exists")
    return {"id": user["id"], "username": user["username"], "role": user["role"]}


@auth_router.post("/register", status_code=201)
async def register(body: UserCreate, _admin=Depends(superadmin_required)):
    """Создание нового пользователя. Только главный администратор."""
    return _create_user(body.username, body.password, body.role or EDITOR)


@auth_router.get("/users")
async def list_users(_admin=Depends(superadmin_required)):
    """Список всех пользователей. Только главный администратор."""
    with get_cursor() as cur:
        cur.execute("SELECT id, username, role, created_at FROM admin_users ORDER BY id")
        return cur.fetchall()


@auth_router.post("/users", status_code=201)
async def create_user(body: UserCreate, _admin=Depends(superadmin_required)):
    """Создать редактора (или другого пользователя). Только главный администратор."""
    return _create_user(body.username, body.password, body.role or EDITOR)


@auth_router.delete("/users/{user_id}", status_code=204)
async def delete_user(user_id: int, admin=Depends(superadmin_required)):
    """Удалить пользователя. Только главный администратор. Нельзя удалить
    себя или последнего главного администратора."""
    if user_id == admin["id"]:
        raise HTTPException(status_code=400, detail="Нельзя удалить собственную учётную запись")

    with get_cursor() as cur:
        cur.execute("SELECT role FROM admin_users WHERE id = %s", (user_id,))
        row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Пользователь не найден")

    if row["role"] == SUPERADMIN:
        with get_cursor() as cur:
            cur.execute("SELECT COUNT(*) AS n FROM admin_users WHERE role = %s", (SUPERADMIN,))
            if cur.fetchone()["n"] <= 1:
                raise HTTPException(
                    status_code=400,
                    detail="Нельзя удалить последнего главного администратора",
                )

    with get_cursor() as cur:
        cur.execute("DELETE FROM admin_users WHERE id = %s", (user_id,))


@auth_router.get("/me")
async def me(user=Depends(admin_required)):
    return {"id": user["id"], "username": user["username"], "role": user["role"]}


@auth_router.post("/change-password")
async def change_password(body: PasswordChange, user=Depends(admin_required)):
    """Сменить собственный пароль. Доступно любому авторизованному пользователю.

    Неверный текущий пароль отдаём как 400 (а не 401), чтобы клиентский
    перехватчик не принял это за истёкшую сессию и не разлогинил.
    """
    if len(body.new_password) < 6:
        raise HTTPException(status_code=422, detail="New password must be at least 6 characters")

    with get_cursor() as cur:
        cur.execute("SELECT password_hash FROM admin_users WHERE id = %s", (user["id"],))
        row = cur.fetchone()

    if not row or not bcrypt.checkpw(body.current_password.encode(), row["password_hash"].encode()):
        raise HTTPException(status_code=400, detail="Current password is incorrect")

    new_hash = bcrypt.hashpw(body.new_password.encode(), bcrypt.gensalt()).decode()
    with get_cursor() as cur:
        cur.execute(
            "UPDATE admin_users SET password_hash = %s WHERE id = %s",
            (new_hash, user["id"]),
        )

    return {"status": "ok"}


@auth_router.post("/login")
async def login(body: AuthRequest):
    with get_cursor() as cur:
        cur.execute(
            "SELECT id, username, password_hash, role FROM admin_users WHERE username = %s",
            (body.username,),
        )
        user = cur.fetchone()

    if not user or not bcrypt.checkpw(body.password.encode(), user["password_hash"].encode()):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    payload = {
        # PyJWT >= 2.10 требует, чтобы claim `sub` был строкой — иначе декодирование
        # токена падает с InvalidTokenError ("Invalid token").
        "sub": str(user["id"]),
        "username": user["username"],
        "role": user["role"],
        "exp": datetime.now(timezone.utc) + timedelta(hours=24),
    }
    token = jwt.encode(payload, get_jwt_secret(), algorithm="HS256")

    return {
        "token": token,
        "user": {"id": user["id"], "username": user["username"], "role": user["role"]},
    }
