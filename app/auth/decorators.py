import jwt
from fastapi import Depends, Header, HTTPException

from app.config import get_jwt_secret
from app.db import SUPERADMIN, get_cursor


async def admin_required(authorization: str = Header(...)):
    """Проверяет Bearer-JWT и возвращает пользователя.

    Любой авторизованный пользователь (editor или superadmin) проходит —
    используется на эндпоинтах добавления новых записей.
    """
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing authentication token")

    token = authorization[7:]
    try:
        payload = jwt.decode(token, get_jwt_secret(), algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token has expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")

    with get_cursor() as cur:
        cur.execute(
            "SELECT id, username, role FROM admin_users WHERE id = %s",
            (int(payload["sub"]),),
        )
        user = cur.fetchone()

    if not user:
        raise HTTPException(status_code=401, detail="User not found")

    return user


async def superadmin_required(user=Depends(admin_required)):
    """Только главный администратор: правка существующих записей и управление
    пользователями."""
    if user.get("role") != SUPERADMIN:
        raise HTTPException(status_code=403, detail="Superadmin privileges required")
    return user
