"""SQLite database connection, schema migrations, and initial seed helpers."""

import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "smartmarks.db"

DEFAULT_GRADING_CONFIG = {
    "pass_mark": int(os.getenv("DEFAULT_PASS_MARK", "40")),
    "scale": [
        {"grade": "A+", "min": 90},
        {"grade": "A", "min": 80},
        {"grade": "B+", "min": 70},
        {"grade": "B", "min": 60},
        {"grade": "C", "min": 50},
        {"grade": "D", "min": 40},
        {"grade": "F", "min": 0},
    ],
}

DEFAULT_ROLE_PERMISSIONS = {
    "teacher": {
        "can_upload_sheets": 1,
        "can_view_all_students": 1,
        "can_use_text_chat": 1,
        "can_use_live_voice": 1,
        "can_view_subject_gaps": 1,
        "can_view_leaderboard": 1,
        "leaderboard_anonymized": 0,
    },
    "student": {
        "can_upload_sheets": 0,
        "can_view_all_students": 0,
        "can_use_text_chat": 1,
        "can_use_live_voice": 1,
        "can_view_subject_gaps": 1,
        "can_view_leaderboard": 1,
        "leaderboard_anonymized": 1,
    },
    "parent": {
        "can_upload_sheets": 0,
        "can_view_all_students": 0,
        "can_use_text_chat": 1,
        "can_use_live_voice": 1,
        "can_view_subject_gaps": 1,
        "can_view_leaderboard": 0,
        "leaderboard_anonymized": 1,
    },
}


def get_db_path() -> Path:
    """Return configured SQLite database path."""
    env_path = os.getenv("SMARTMARKS_DB_PATH")
    return Path(env_path) if env_path else DEFAULT_DB_PATH


@contextmanager
def get_db():
    """Yield a SQLite connection with Row factory and foreign keys enabled."""
    conn = sqlite3.connect(str(get_db_path()), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(hash_password_fn) -> None:
    """Create tables if missing and seed default Admin, departments, classes, and permissions."""
    with get_db() as conn:
        cur = conn.cursor()

        cur.executescript(
            """
            CREATE TABLE IF NOT EXISTS departments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                code TEXT NOT NULL UNIQUE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS classes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                department_id INTEGER REFERENCES departments(id) ON DELETE SET NULL,
                classroom_code TEXT NOT NULL DEFAULT '001',
                degree TEXT NOT NULL DEFAULT 'B.E.',
                name TEXT NOT NULL,
                semester TEXT NOT NULL DEFAULT 'Semester 1',
                grading_config_json TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(name, semester)
            );

            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                student_code TEXT,
                password_hash TEXT NOT NULL,
                password_plain TEXT,
                role TEXT NOT NULL CHECK(role IN ('admin', 'teacher', 'student', 'parent')),
                is_active INTEGER NOT NULL DEFAULT 1,
                class_id INTEGER REFERENCES classes(id) ON DELETE SET NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS parent_student_links (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                parent_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(parent_id, student_id)
            );

            CREATE TABLE IF NOT EXISTS role_permissions (
                role TEXT PRIMARY KEY CHECK(role IN ('teacher', 'student', 'parent')),
                can_upload_sheets INTEGER NOT NULL DEFAULT 0,
                can_view_all_students INTEGER NOT NULL DEFAULT 0,
                can_use_text_chat INTEGER NOT NULL DEFAULT 1,
                can_use_live_voice INTEGER NOT NULL DEFAULT 1,
                can_view_subject_gaps INTEGER NOT NULL DEFAULT 1,
                can_view_leaderboard INTEGER NOT NULL DEFAULT 1,
                leaderboard_anonymized INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS grade_sheets (
                id TEXT PRIMARY KEY,
                class_id INTEGER REFERENCES classes(id) ON DELETE SET NULL,
                title TEXT NOT NULL,
                exam_name TEXT NOT NULL,
                semester TEXT NOT NULL,
                pass_mark INTEGER NOT NULL DEFAULT 40,
                uploaded_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
                summary_json TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS marks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sheet_id TEXT NOT NULL REFERENCES grade_sheets(id) ON DELETE CASCADE,
                class_id INTEGER REFERENCES classes(id) ON DELETE SET NULL,
                exam_name TEXT NOT NULL,
                semester TEXT NOT NULL,
                student_code TEXT NOT NULL,
                student_name TEXT NOT NULL,
                student_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                subject TEXT NOT NULL,
                score REAL NOT NULL,
                max_score REAL NOT NULL DEFAULT 100
            );

            CREATE INDEX IF NOT EXISTS idx_marks_sheet ON marks(sheet_id);
            CREATE INDEX IF NOT EXISTS idx_marks_student ON marks(student_code, student_name);

            CREATE TABLE IF NOT EXISTS attendance (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                class_id INTEGER REFERENCES classes(id) ON DELETE SET NULL,
                student_code TEXT NOT NULL,
                student_name TEXT NOT NULL,
                total_days INTEGER NOT NULL,
                attended_days INTEGER NOT NULL,
                percentage REAL NOT NULL,
                recorded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS study_plans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                sheet_id TEXT,
                weak_subjects_json TEXT NOT NULL,
                schedule_json TEXT NOT NULL,
                completed_tasks_json TEXT NOT NULL DEFAULT '[]',
                completion_pct REAL NOT NULL DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS chat_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                sheet_id TEXT,
                sender TEXT NOT NULL CHECK(sender IN ('user', 'assistant')),
                mode TEXT NOT NULL DEFAULT 'text' CHECK(mode IN ('text', 'voice')),
                language TEXT NOT NULL DEFAULT 'English',
                message TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE INDEX IF NOT EXISTS idx_chat_user ON chat_history(user_id, created_at);

            CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                severity TEXT NOT NULL DEFAULT 'info' CHECK(severity IN ('info', 'warning', 'alert')),
                is_read INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                actor_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                action TEXT NOT NULL,
                target_type TEXT,
                target_id TEXT,
                details_json TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS rag_chunks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sheet_id TEXT NOT NULL REFERENCES grade_sheets(id) ON DELETE CASCADE,
                chunk_type TEXT NOT NULL,
                metadata_json TEXT NOT NULL,
                content TEXT NOT NULL,
                embedding_json TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_rag_sheet ON rag_chunks(sheet_id);
            """
        )

        # Safe migration for existing databases
        cols = [r["name"] for r in cur.execute("PRAGMA table_info(users)").fetchall()]
        if "password_plain" not in cols:
            cur.execute("ALTER TABLE users ADD COLUMN password_plain TEXT")

        cls_cols = [r["name"] for r in cur.execute("PRAGMA table_info(classes)").fetchall()]
        if "classroom_code" not in cls_cols:
            cur.execute("ALTER TABLE classes ADD COLUMN classroom_code TEXT NOT NULL DEFAULT '001'")
        if "degree" not in cls_cols:
            cur.execute("ALTER TABLE classes ADD COLUMN degree TEXT NOT NULL DEFAULT 'B.E.'")

        # Clean up duplicate grade_sheets keeping only the latest per (exam_name, semester)
        cur.execute(
            """
            DELETE FROM grade_sheets
            WHERE id NOT IN (
                SELECT id FROM (
                    SELECT id, ROW_NUMBER() OVER (
                        PARTITION BY LOWER(exam_name), LOWER(semester)
                        ORDER BY created_at DESC, rowid DESC
                    ) AS rn
                    FROM grade_sheets
                ) WHERE rn = 1
            )
            """
        )

        # Seed default department & class
        cur.execute(
            "INSERT OR IGNORE INTO departments (name, code) VALUES (?, ?)",
            ("Computer Science & Engineering", "CSE"),
        )
        dept = cur.execute("SELECT id FROM departments WHERE code = 'CSE'").fetchone()
        if dept:
            cur.execute(
                """
                INSERT OR IGNORE INTO classes (department_id, name, semester, grading_config_json)
                VALUES (?, ?, ?, ?)
                """,
                (dept["id"], "CSE - Section A", "Semester 1", json.dumps(DEFAULT_GRADING_CONFIG)),
            )

        # Seed role permissions
        for role_name, perms in DEFAULT_ROLE_PERMISSIONS.items():
            cur.execute(
                """
                INSERT OR IGNORE INTO role_permissions (
                    role, can_upload_sheets, can_view_all_students, can_use_text_chat,
                    can_use_live_voice, can_view_subject_gaps, can_view_leaderboard, leaderboard_anonymized
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    role_name,
                    perms["can_upload_sheets"],
                    perms["can_view_all_students"],
                    perms["can_use_text_chat"],
                    perms["can_use_live_voice"],
                    perms["can_view_subject_gaps"],
                    perms["can_view_leaderboard"],
                    perms["leaderboard_anonymized"],
                ),
            )

        # Seed default Admin from .env
        admin_email = os.getenv("ADMIN_EMAIL", "admin@smartmarks.ai").strip().lower()
        admin_password = os.getenv("ADMIN_PASSWORD", "Admin@123")
        existing_admin = cur.execute(
            "SELECT id FROM users WHERE email = ?", (admin_email,)
        ).fetchone()
        if not existing_admin:
            cur.execute(
                """
                INSERT INTO users (full_name, email, password_hash, role, is_active)
                VALUES (?, ?, ?, 'admin', 1)
                """,
                ("System Administrator", admin_email, hash_password_fn(admin_password)),
            )


def log_audit(actor_id: int | None, action: str, target_type: str = "", target_id: str = "", details: dict | None = None) -> None:
    """Insert an audit log record."""
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO audit_logs (actor_id, action, target_type, target_id, details_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            (actor_id, action, target_type, str(target_id), json.dumps(details or {})),
        )


def create_notification(user_id: int, title: str, message: str, severity: str = "info") -> None:
    """Create a notification for a user."""
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO notifications (user_id, title, message, severity)
            VALUES (?, ?, ?, ?)
            """,
            (user_id, title, message, severity),
        )
