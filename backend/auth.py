"""Authentication, password hashing, JWT utilities, and strict RBAC guards."""

import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
import jwt
from fastapi import Depends, HTTPException, Query, Request, status
from backend.database import get_db

JWT_ALGORITHM = "HS256"
TOKEN_EXPIRE_HOURS = 24


def _get_jwt_secret() -> str:
    return os.getenv("JWT_SECRET", "smartmarks-ai-super-secret-change-in-production")


def hash_password(password: str) -> str:
    """Hash a password with a random 16-byte salt using PBKDF2-HMAC-SHA256."""
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"{salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored salt$hash string."""
    try:
        salt, expected_hex = stored_hash.split("$", 1)
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return hmac.compare_digest(dk.hex(), expected_hex)


def create_access_token(user_id: int, role: str, email: str) -> str:
    """Create a signed JWT token for an authenticated user."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "role": role,
        "email": email,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=TOKEN_EXPIRE_HOURS)).timestamp()),
    }
    return jwt.encode(payload, _get_jwt_secret(), algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> dict:
    """Decode and validate a JWT token."""
    try:
        return jwt.decode(token, _get_jwt_secret(), algorithms=[JWT_ALGORITHM])
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired. Please sign in again.") from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authentication token.") from exc


def get_role_permissions(role: str) -> dict[str, bool]:
    """Return live permission flags for the given role."""
    if role == "admin":
        return {
            "can_upload_sheets": True,
            "can_view_all_students": True,
            "can_use_text_chat": True,
            "can_use_live_voice": True,
            "can_view_subject_gaps": True,
            "can_view_leaderboard": True,
            "leaderboard_anonymized": False,
        }
    with get_db() as conn:
        row = conn.execute("SELECT * FROM role_permissions WHERE role = ?", (role,)).fetchone()
    if not row:
        return {
            "can_upload_sheets": False,
            "can_view_all_students": False,
            "can_use_text_chat": True,
            "can_use_live_voice": True,
            "can_view_subject_gaps": True,
            "can_view_leaderboard": False,
            "leaderboard_anonymized": True,
        }
    return {
        "can_upload_sheets": bool(row["can_upload_sheets"]),
        "can_view_all_students": bool(row["can_view_all_students"]),
        "can_use_text_chat": bool(row["can_use_text_chat"]),
        "can_use_live_voice": bool(row["can_use_live_voice"]),
        "can_view_subject_gaps": bool(row["can_view_subject_gaps"]),
        "can_view_leaderboard": bool(row["can_view_leaderboard"]),
        "leaderboard_anonymized": bool(row["leaderboard_anonymized"]),
    }


def fetch_user_by_id(user_id: int) -> dict | None:
    """Fetch a user row + permissions from SQLite."""
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT u.id, u.full_name, u.email, u.student_code, u.role, u.is_active, u.class_id, u.created_at,
                   c.name AS class_name, c.semester AS class_semester
            FROM users u
            LEFT JOIN classes c ON u.class_id = c.id
            WHERE u.id = ?
            """,
            (user_id,),
        ).fetchone()
    if not row:
        return None
    user = dict(row)
    user["is_active"] = bool(user["is_active"])
    user["permissions"] = get_role_permissions(user["role"])
    return user


def get_current_user(request: Request, token: str | None = Query(default=None)) -> dict:
    """FastAPI dependency extracting and validating the current authenticated user."""
    auth_header = request.headers.get("Authorization", "")
    raw_token = None
    if auth_header.startswith("Bearer "):
        raw_token = auth_header.split(" ", 1)[1].strip()
    elif token:
        raw_token = token.strip()

    if not raw_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")

    payload = decode_access_token(raw_token)
    user = fetch_user_by_id(int(payload["sub"]))
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User account not found.")
    if not user["is_active"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is suspended. Contact Admin.")
    return user


def require_roles(*allowed_roles: str):
    """Dependency enforcing that the user has one of the allowed roles."""
    def checker(user: dict = Depends(get_current_user)) -> dict:
        if user["role"] not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access restricted to: {', '.join(allowed_roles)}.",
            )
        return user
    return checker


def require_permission(perm_key: str):
    """Dependency enforcing a dynamic Admin-controlled permission flag."""
    def checker(user: dict = Depends(get_current_user)) -> dict:
        if user["role"] == "admin":
            return user
        if not user.get("permissions", {}).get(perm_key, False):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission '{perm_key}' is disabled for {user['role']}s by Admin.",
            )
        return user
    return checker


def get_linked_students_for_parent(parent_id: int) -> list[dict]:
    """Return all student user records linked to a given parent."""
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT u.id, u.full_name, u.email, u.student_code, u.class_id
            FROM parent_student_links psl
            JOIN users u ON psl.student_id = u.id
            WHERE psl.parent_id = ? AND u.role = 'student'
            ORDER BY u.full_name
            """,
            (parent_id,),
        ).fetchall()
    return [dict(r) for r in rows]
