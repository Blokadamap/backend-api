import os

import bcrypt
import psycopg2
from psycopg2.extras import RealDictCursor

_conn = None

# Допустимые роли. superadmin — полный доступ (правка + управление
# пользователями), editor — только добавление новых записей.
SUPERADMIN = "superadmin"
EDITOR = "editor"
ROLES = (SUPERADMIN, EDITOR)


def get_connection():
    global _conn
    if _conn is None or _conn.closed:
        _conn = psycopg2.connect(
            host=os.getenv("ADMIN_DB_HOST", "localhost"),
            port=int(os.getenv("ADMIN_DB_PORT", 5432)),
            dbname=os.getenv("ADMIN_DB_NAME", "admin"),
            user=os.getenv("ADMIN_DB_USER", "admin"),
            password=os.getenv("ADMIN_DB_PASSWORD", "admin"),
        )
        _conn.autocommit = True
    return _conn


def get_cursor():
    return get_connection().cursor(cursor_factory=RealDictCursor)


def init_db():
    with get_cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS admin_users (
                id SERIAL PRIMARY KEY,
                username VARCHAR(150) UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role VARCHAR(20) NOT NULL DEFAULT 'editor',
                created_at TIMESTAMP DEFAULT NOW()
            );
            """
        )
        # Для уже существующих БД, созданных до появления ролей.
        cur.execute(
            "ALTER TABLE admin_users ADD COLUMN IF NOT EXISTS role VARCHAR(20) NOT NULL DEFAULT 'editor';"
        )

    _ensure_bootstrap_superadmin()


def _ensure_bootstrap_superadmin():
    """Создаёт первого главного администратора, если в системе ещё нет ни одного.

    Логин/пароль берутся из переменных окружения BOOTSTRAP_ADMIN_USERNAME /
    BOOTSTRAP_ADMIN_PASSWORD (по умолчанию admin / admin — поменяйте в проде).
    """
    username = os.getenv("BOOTSTRAP_ADMIN_USERNAME", "admin")
    password = os.getenv("BOOTSTRAP_ADMIN_PASSWORD", "admin")

    with get_cursor() as cur:
        cur.execute("SELECT COUNT(*) AS n FROM admin_users WHERE role = %s", (SUPERADMIN,))
        if cur.fetchone()["n"] > 0:
            return

        password_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
        cur.execute(
            """
            INSERT INTO admin_users (username, password_hash, role)
            VALUES (%s, %s, %s)
            ON CONFLICT (username) DO UPDATE SET role = EXCLUDED.role
            """,
            (username, password_hash, SUPERADMIN),
        )
