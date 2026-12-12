"""SmartMarks AI FastAPI application: page routes, RBAC APIs, analytics, reports, RAG, & Live Voice."""

import io
import json
import os
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pandas as pd
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, UploadFile, WebSocket, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from backend.admin import router as admin_router
from backend.analyzer import (
    analyze_grade_dataframe,
    compute_attendance_correlation,
    compute_class_predictions,
    compute_student_progress_and_prediction,
    parse_attendance_file,
    parse_grade_file,
)
from backend.auth import (
    create_access_token,
    get_current_user,
    get_linked_students_for_parent,
    get_role_permissions,
    hash_password,
    require_permission,
    require_roles,
    verify_password,
)
from backend.chatbot import generate_chat_reply, generate_voice_stream, get_user_chat_history
from backend.database import DEFAULT_GRADING_CONFIG, create_notification, get_db, init_db, log_audit
from backend.live_voice import handle_live_voice_ws
from backend.models import (
    AttendanceUpdateRequest,
    ChatRequest,
    GradingConfigRequest,
    LoginRequest,
    PracticeQuestionsRequest,
    SheetSubjectAddRequest,
    SheetSubjectRenameRequest,
    SignupRequest,
    StudyPlanGenerateRequest,
    StudyTaskToggleRequest,
    TeacherAddStudentRequest,
    TeacherCreateClassRequest,
    TeacherUpdateSheetStudentRequest,
    TeacherUpdateStudentRequest,
    WhatIfRequest,
)
from backend.planner import (
    calculate_what_if,
    generate_practice_questions,
    generate_study_plan,
    toggle_study_task,
)
from backend.rag import index_sheet_for_rag
from backend.reports import (
    generate_class_excel_report,
    generate_class_pdf_report,
    generate_student_pdf_report,
)

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
SAMPLE_DIR = BASE_DIR / "sample_data"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db(hash_password)
    yield


app = FastAPI(title="SmartMarks AI", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(admin_router)

if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


# ---------------------------------------------------------------------------
# HTML Page Routes (Separate Multi-Page Architecture)
# ---------------------------------------------------------------------------
def _serve_page(filename: str):
    path = FRONTEND_DIR / filename
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Page {filename} not found.")
    return FileResponse(str(path))


@app.get("/")
@app.get("/login")
def page_login():
    return _serve_page("login.html")


@app.get("/student-login")
def page_student_login():
    return _serve_page("student-login.html")


@app.get("/teacher-dashboard")
def page_teacher():
    return _serve_page("teacher-dashboard.html")


@app.get("/student-dashboard")
def page_student():
    return _serve_page("student-dashboard.html")


@app.get("/parent-dashboard")
def page_parent():
    return _serve_page("parent-dashboard.html")


@app.get("/admin")
def page_admin():
    return _serve_page("admin.html")


# ---------------------------------------------------------------------------
# Health & Public Metadata
# ---------------------------------------------------------------------------
@app.get("/api/health")
def health_check():
    api_key = os.getenv("GEMINI_API_KEY", "")
    return {
        "status": "ok",
        "gemini_configured": bool(api_key and not api_key.startswith("your_")),
        "text_model": os.getenv("GEMINI_TEXT_MODEL", "gemini-4-hydrogen"),
        "live_model": os.getenv("GEMINI_LIVE_MODEL", "gemini-4-hydrogen"),
    }


@app.get("/api/classes")
def public_classes():
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT c.id, c.classroom_code, c.degree, c.name, c.semester, c.grading_config_json,
                   d.name AS department_name, d.code AS department_code
            FROM classes c
            LEFT JOIN departments d ON c.department_id = d.id
            ORDER BY c.classroom_code, c.name, c.semester
            """
        ).fetchall()
    return {"classes": [dict(r) for r in rows]}


# ---------------------------------------------------------------------------
# Authentication (Sign Up, Sign In, Sign Out, Me)
# ---------------------------------------------------------------------------
@app.post("/api/auth/signup", status_code=status.HTTP_201_CREATED)
def signup(payload: SignupRequest):
    email = payload.email.strip().lower()
    with get_db() as conn:
        if conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone():
            raise HTTPException(status_code=409, detail="An account with this email already exists.")
        cur = conn.execute(
            """
            INSERT INTO users (full_name, email, student_code, password_hash, password_plain, role, is_active, class_id)
            VALUES (?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                payload.full_name.strip(),
                email,
                payload.student_code.strip() if payload.student_code else None,
                hash_password(payload.password),
                payload.password,
                payload.role,
                payload.class_id,
            ),
        )
        user_id = cur.lastrowid

    token = create_access_token(user_id, payload.role, email)
    log_audit(user_id, "USER_SIGNUP", "user", str(user_id), {"role": payload.role})
    return {
        "token": token,
        "user": {
            "id": user_id,
            "full_name": payload.full_name.strip(),
            "email": email,
            "role": payload.role,
            "student_code": payload.student_code,
            "permissions": get_role_permissions(payload.role),
        },
    }


@app.post("/api/auth/login")
def login(payload: LoginRequest):
    identifier = payload.email.strip()
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE LOWER(email) = LOWER(?) OR (student_code IS NOT NULL AND UPPER(student_code) = UPPER(?))",
            (identifier, identifier),
        ).fetchone()
    if not row or not verify_password(payload.password, row["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email/student code or password.")
    if not row["is_active"]:
        raise HTTPException(status_code=403, detail="Your account is suspended. Please contact Admin.")
    if payload.role and row["role"] != payload.role:
        raise HTTPException(status_code=403, detail=f"This account is registered as '{row['role']}', not '{payload.role}'.")

    token = create_access_token(row["id"], row["role"], row["email"])
    log_audit(row["id"], "USER_LOGIN", "user", str(row["id"]), {"role": row["role"]})
    return {
        "token": token,
        "user": {
            "id": row["id"],
            "full_name": row["full_name"],
            "email": row["email"],
            "role": row["role"],
            "student_code": row["student_code"],
            "class_id": row["class_id"],
            "permissions": get_role_permissions(row["role"]),
        },
    }


@app.post("/api/auth/logout")
def logout(user: dict = Depends(get_current_user)):
    log_audit(user["id"], "USER_LOGOUT", "user", str(user["id"]), {})
    return {"message": "Signed out successfully."}


@app.get("/api/auth/me")
def get_me(user: dict = Depends(get_current_user)):
    return {"user": user}


# ---------------------------------------------------------------------------
# Teacher: Full Student Control (List, Add, Edit, Delete Students Only)
# ---------------------------------------------------------------------------
@app.post("/api/teacher/classes", status_code=status.HTTP_201_CREATED)
def teacher_create_class(payload: TeacherCreateClassRequest, user: dict = Depends(require_roles("teacher", "admin"))):
    """Allow teachers and admins to create a new class/section."""
    dept_name = payload.department_name.strip()
    dept_code = "".join(w[0] for w in dept_name.split()[:4]).upper() or "GEN"
    with get_db() as conn:
        conn.execute("INSERT OR IGNORE INTO departments (name, code) VALUES (?, ?)", (dept_name, dept_code))
        dept = conn.execute("SELECT id FROM departments WHERE name = ?", (dept_name,)).fetchone()
        existing = conn.execute(
            "SELECT id FROM classes WHERE LOWER(name) = LOWER(?) AND LOWER(semester) = LOWER(?)",
            (payload.class_name.strip(), payload.semester.strip()),
        ).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="Class with this name and semester already exists.")
        cur = conn.execute(
            "INSERT INTO classes (department_id, classroom_code, degree, name, semester, grading_config_json) VALUES (?, ?, ?, ?, ?, ?)",
            (dept["id"], payload.classroom_code.strip(), payload.degree.strip(), payload.class_name.strip(), payload.semester.strip(), json.dumps(DEFAULT_GRADING_CONFIG)),
        )
        new_id = cur.lastrowid
    log_audit(user["id"], "TEACHER_CREATE_CLASS", "class", str(new_id), payload.model_dump())
    return {
        "id": new_id,
        "classroom_code": payload.classroom_code.strip(),
        "degree": payload.degree.strip(),
        "name": payload.class_name.strip(),
        "semester": payload.semester.strip(),
        "department_name": dept_name,
    }


@app.get("/api/teacher/students")
def teacher_list_students(class_id: int | None = None, user: dict = Depends(require_roles("teacher", "admin"))):
    """List student accounts, optionally filtered by class_id."""
    with get_db() as conn:
        if class_id is not None:
            rows = conn.execute(
                """
                SELECT id, full_name, email, student_code, password_plain, is_active, class_id, created_at
                FROM users
                WHERE role = 'student' AND class_id = ?
                ORDER BY created_at DESC, id DESC
                """,
                (class_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, full_name, email, student_code, password_plain, is_active, class_id, created_at
                FROM users
                WHERE role = 'student'
                ORDER BY created_at DESC, id DESC
                """
            ).fetchall()
    return {"students": [dict(r) | {"is_active": bool(r["is_active"])} for r in rows]}


@app.patch("/api/teacher/students/{student_id}")
def teacher_update_student(
    student_id: int,
    payload: TeacherUpdateStudentRequest,
    user: dict = Depends(require_roles("teacher", "admin")),
):
    """Teachers can edit Student accounts only (cannot edit Teachers or Admins)."""
    with get_db() as conn:
        existing = conn.execute("SELECT * FROM users WHERE id = ? AND role = 'student'", (student_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Student account not found.")

        new_name = payload.full_name.strip() if payload.full_name else existing["full_name"]
        new_email = payload.email.strip().lower() if payload.email else existing["email"]
        if new_email != existing["email"] and conn.execute("SELECT id FROM users WHERE email = ? AND id != ?", (new_email, student_id)).fetchone():
            raise HTTPException(status_code=409, detail="Email already in use.")

        new_code = payload.student_code.strip() if payload.student_code is not None else existing["student_code"]
        if new_code and new_code != existing["student_code"]:
            if conn.execute("SELECT id FROM users WHERE UPPER(student_code) = UPPER(?) AND id != ?", (new_code, student_id)).fetchone():
                raise HTTPException(status_code=409, detail=f"Student code '{new_code}' already exists.")

        new_active = int(payload.is_active) if payload.is_active is not None else existing["is_active"]
        new_pw_hash = hash_password(payload.password) if payload.password else existing["password_hash"]
        new_pw_plain = payload.password if payload.password else existing["password_plain"]

        conn.execute(
            """
            UPDATE users
            SET full_name = ?, email = ?, student_code = ?, password_hash = ?, password_plain = ?, is_active = ?
            WHERE id = ? AND role = 'student'
            """,
            (new_name, new_email, new_code, new_pw_hash, new_pw_plain, new_active, student_id),
        )
    log_audit(user["id"], "TEACHER_UPDATE_STUDENT", "user", str(student_id), {"email": new_email, "student_code": new_code})
    return {"message": "Student updated successfully."}


@app.delete("/api/teacher/students/{student_id}")
def teacher_delete_student(student_id: int, user: dict = Depends(require_roles("teacher", "admin"))):
    """Teachers can delete Student accounts only."""
    with get_db() as conn:
        res = conn.execute("DELETE FROM users WHERE id = ? AND role = 'student'", (student_id,))
        if res.rowcount == 0:
            raise HTTPException(status_code=404, detail="Student account not found.")
    log_audit(user["id"], "TEACHER_DELETE_STUDENT", "user", str(student_id), {})
    return {"message": "Student deleted."}


@app.post("/api/teacher/students", status_code=status.HTTP_201_CREATED)
def teacher_add_student(payload: TeacherAddStudentRequest, user: dict = Depends(require_roles("teacher", "admin"))):
    """Teachers can add Student accounts ONLY (role strictly locked to 'student')."""
    email = payload.email.strip().lower()
    s_code = payload.student_code.strip() if payload.student_code else None
    with get_db() as conn:
        if conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone():
            raise HTTPException(status_code=409, detail="Duplicate detected: Email already exists.")
        if s_code and conn.execute("SELECT id FROM users WHERE UPPER(student_code) = UPPER(?)", (s_code,)).fetchone():
            raise HTTPException(status_code=409, detail=f"Duplicate detected: Student code '{s_code}' already exists.")
        cur = conn.execute(
            """
            INSERT INTO users (full_name, email, student_code, password_hash, password_plain, role, is_active, class_id)
            VALUES (?, ?, ?, ?, ?, 'student', 1, ?)
            """,
            (payload.full_name.strip(), email, s_code, hash_password(payload.password), payload.password, payload.class_id),
        )
        new_id = cur.lastrowid

    log_audit(user["id"], "TEACHER_ADD_STUDENT", "user", str(new_id), {"email": email, "student_code": s_code})
    return {"id": new_id, "email": email, "student_code": s_code, "role": "student", "message": "Student added."}


@app.post("/api/teacher/students/bulk")
async def teacher_bulk_import_students(
    file: UploadFile = File(...),
    class_id: int | None = Form(default=None),
    user: dict = Depends(require_roles("teacher", "admin")),
):
    """Bulk import Student accounts from Excel/CSV with duplicate email/code detection."""
    raw = await file.read()
    fname = (file.filename or "").lower()
    if fname.endswith(".csv"):
        df = pd.read_csv(io.BytesIO(raw))
    elif fname.endswith((".xlsx", ".xls")):
        df = pd.read_excel(io.BytesIO(raw))
    else:
        raise HTTPException(status_code=400, detail="Upload a .csv or .xlsx file.")

    df.columns = [str(c).strip().lower() for c in df.columns]
    name_col = next((c for c in df.columns if "name" in c), None)
    email_col = next((c for c in df.columns if "email" in c), None)
    code_col = next((c for c in df.columns if any(k in c for k in ["code", "roll", "id"])), None)

    if not name_col or not email_col:
        raise HTTPException(status_code=400, detail="File must include 'full_name' (or 'name') and 'email' columns.")

    added = []
    duplicates = []
    with get_db() as conn:
        for _, row in df.dropna(subset=[name_col, email_col]).iterrows():
            full_name = str(row[name_col]).strip()
            email = str(row[email_col]).strip().lower()
            s_code = str(row[code_col]).strip() if code_col and pd.notna(row[code_col]) else None

            dup_email = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
            dup_code = (
                conn.execute("SELECT id FROM users WHERE UPPER(student_code) = UPPER(?)", (s_code,)).fetchone()
                if s_code
                else None
            )
            if dup_email or dup_code:
                duplicates.append({"full_name": full_name, "email": email, "student_code": s_code, "reason": "Duplicate email or code"})
                continue

            conn.execute(
                """
                INSERT INTO users (full_name, email, student_code, password_hash, password_plain, role, is_active, class_id)
                VALUES (?, ?, ?, ?, 'Student@123', 'student', 1, ?)
                """,
                (full_name, email, s_code, hash_password("Student@123"), class_id),
            )
            added.append({"full_name": full_name, "email": email, "student_code": s_code})

    log_audit(user["id"], "BULK_IMPORT_STUDENTS", "users", str(len(added)), {"added": len(added), "duplicates": len(duplicates)})
    return {"added_count": len(added), "duplicate_count": len(duplicates), "added": added, "duplicates": duplicates}


# ---------------------------------------------------------------------------
# Grade Sheet Upload, Sample Loader & Custom Grading Config
# ---------------------------------------------------------------------------
def _persist_grade_sheet(
    df: pd.DataFrame,
    code_col: str,
    name_col: str,
    subject_cols: list[str],
    title: str,
    exam_name: str,
    semester: str,
    pass_mark: int,
    class_id: int | None,
    uploaded_by: int,
) -> dict[str, Any]:
    grading_scale = DEFAULT_GRADING_CONFIG["scale"]
    if class_id:
        with get_db() as conn:
            cls_row = conn.execute("SELECT grading_config_json FROM classes WHERE id = ?", (class_id,)).fetchone()
            if cls_row:
                cfg = json.loads(cls_row["grading_config_json"])
                grading_scale = cfg.get("scale", grading_scale)

    summary = analyze_grade_dataframe(df, code_col, name_col, subject_cols, pass_mark=pass_mark, grading_scale=grading_scale)
    sheet_id = uuid.uuid4().hex[:12]

    with get_db() as conn:
        # Replace existing sheet with same (exam_name, semester, class_id) so each class stays independent
        if class_id is not None:
            conn.execute(
                "DELETE FROM grade_sheets WHERE LOWER(exam_name) = LOWER(?) AND LOWER(semester) = LOWER(?) AND class_id = ?",
                (exam_name.strip(), semester.strip(), class_id),
            )
        else:
            conn.execute(
                "DELETE FROM grade_sheets WHERE LOWER(exam_name) = LOWER(?) AND LOWER(semester) = LOWER(?) AND class_id IS NULL",
                (exam_name.strip(), semester.strip()),
            )
        conn.execute(
            """
            INSERT INTO grade_sheets (id, class_id, title, exam_name, semester, pass_mark, uploaded_by, summary_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (sheet_id, class_id, title, exam_name.strip(), semester.strip(), pass_mark, uploaded_by, json.dumps(summary)),
        )
        user_map = {
            (r["student_code"] or "").upper(): r["id"]
            for r in conn.execute("SELECT id, student_code FROM users WHERE role = 'student' AND student_code IS NOT NULL").fetchall()
        }
        default_pw_hash = hash_password("Student@123")
        for stu in summary["students"]:
            code_upper = stu["student_code"].upper()
            s_uid = user_map.get(code_upper)
            if not s_uid:
                auto_email = f"{stu['student_code'].lower()}@smartmarks.ai"
                if conn.execute("SELECT id FROM users WHERE email = ?", (auto_email,)).fetchone():
                    auto_email = f"{stu['student_code'].lower()}.{sheet_id[:4]}@smartmarks.ai"
                cur = conn.execute(
                    """
                    INSERT INTO users (full_name, email, student_code, password_hash, password_plain, role, is_active, class_id)
                    VALUES (?, ?, ?, ?, 'Student@123', 'student', 1, ?)
                    """,
                    (stu["student_name"], auto_email, stu["student_code"], default_pw_hash, class_id),
                )
                s_uid = cur.lastrowid
                user_map[code_upper] = s_uid

            for subj, score in stu["scores"].items():
                conn.execute(
                    """
                    INSERT INTO marks (sheet_id, class_id, exam_name, semester, student_code, student_name, student_user_id, subject, score, max_score)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 100)
                    """,
                    (sheet_id, class_id, exam_name, semester, stu["student_code"], stu["student_name"], s_uid, subj, score),
                )
            if not stu["passed"] and s_uid:
                conn.execute(
                    "INSERT INTO notifications (user_id, title, message, severity) VALUES (?, ?, ?, 'alert')",
                    (
                        s_uid,
                        f"Academic Alert: {exam_name}",
                        f"You scored below pass mark ({pass_mark}) in: {', '.join(stu['weak_subjects'])}. Check your Study Planner.",
                    ),
                )

    rag_count = index_sheet_for_rag(sheet_id, exam_name, semester, summary)
    log_audit(uploaded_by, "UPLOAD_GRADE_SHEET", "grade_sheet", sheet_id, {"exam": exam_name, "rag_chunks": rag_count})
    return {"sheet_id": sheet_id, "exam_name": exam_name, "semester": semester, "rag_chunks": rag_count, "summary": summary}


def _recompute_sheet_from_marks(sheet_id: str) -> dict[str, Any]:
    """Rebuild summary_json and RAG index after a teacher edits or deletes a student's marks."""
    with get_db() as conn:
        sheet = conn.execute("SELECT * FROM grade_sheets WHERE id = ?", (sheet_id,)).fetchone()
        if not sheet:
            raise HTTPException(status_code=404, detail="Grade sheet not found.")
        rows = conn.execute(
            "SELECT student_code, student_name, subject, score FROM marks WHERE sheet_id = ? ORDER BY id ASC",
            (sheet_id,),
        ).fetchall()

        if not rows:
            empty_summary = {
                "kpis": {
                    "total_students": 0, "class_average": 0, "overall_pass_rate": 0,
                    "pass_mark": sheet["pass_mark"], "weakest_subject": "N/A",
                    "weakest_subject_avg": 0, "highest_average": 0, "lowest_average": 0,
                },
                "distribution": [], "subjects": [], "subject_toppers": [],
                "heatmap": [], "leaderboard": [], "students": [],
            }
            conn.execute("UPDATE grade_sheets SET summary_json = ? WHERE id = ?", (json.dumps(empty_summary), sheet_id))
            return empty_summary

        pivoted: dict[str, dict[str, Any]] = {}
        subject_cols: list[str] = []
        for r in rows:
            sc = r["student_code"]
            if sc not in pivoted:
                pivoted[sc] = {"Student_Code": sc, "Student_Name": r["student_name"]}
            pivoted[sc][r["subject"]] = float(r["score"])
            if r["subject"] not in subject_cols:
                subject_cols.append(r["subject"])

        df = pd.DataFrame(list(pivoted.values())).fillna(0.0)
        summary = analyze_grade_dataframe(df, "Student_Code", "Student_Name", subject_cols, pass_mark=int(sheet["pass_mark"]))
        conn.execute("UPDATE grade_sheets SET summary_json = ? WHERE id = ?", (json.dumps(summary), sheet_id))

    index_sheet_for_rag(sheet_id, sheet["exam_name"], sheet["semester"], summary)
    return summary


@app.patch("/api/sheets/{sheet_id}/students/{student_code}")
def teacher_update_sheet_student(
    sheet_id: str,
    student_code: str,
    payload: TeacherUpdateSheetStudentRequest,
    user: dict = Depends(require_roles("teacher", "admin")),
):
    """Edit a student's marks AND login credentials (email/password/name/code) directly from the marks list."""
    new_code = (payload.new_student_code or student_code).strip()
    with get_db() as conn:
        sheet = conn.execute("SELECT id, class_id FROM grade_sheets WHERE id = ?", (sheet_id,)).fetchone()
        if not sheet:
            raise HTTPException(status_code=404, detail="Grade sheet not found.")

        # Update or create linked student user account
        u_row = conn.execute(
            "SELECT * FROM users WHERE role = 'student' AND UPPER(student_code) = UPPER(?)",
            (student_code,),
        ).fetchone()
        if u_row:
            new_email = payload.email.strip().lower() if payload.email else u_row["email"]
            if new_email != u_row["email"] and conn.execute("SELECT id FROM users WHERE email = ? AND id != ?", (new_email, u_row["id"])).fetchone():
                raise HTTPException(status_code=409, detail="Email already in use by another account.")
            new_pw = hash_password(payload.password) if payload.password else u_row["password_hash"]
            new_pw_plain = payload.password if payload.password else u_row["password_plain"]
            conn.execute(
                "UPDATE users SET full_name = ?, email = ?, student_code = ?, password_hash = ?, password_plain = ? WHERE id = ?",
                (payload.student_name.strip(), new_email, new_code, new_pw, new_pw_plain, u_row["id"]),
            )
            s_uid = u_row["id"]
        else:
            new_email = payload.email.strip().lower() if payload.email else f"{new_code.lower()}@smartmarks.ai"
            raw_pw = payload.password or "Student@123"
            new_pw = hash_password(raw_pw)
            cur = conn.execute(
                "INSERT INTO users (full_name, email, student_code, password_hash, password_plain, role, is_active, class_id) VALUES (?, ?, ?, ?, ?, 'student', 1, ?)",
                (payload.student_name.strip(), new_email, new_code, new_pw, raw_pw, sheet["class_id"]),
            )
            s_uid = cur.lastrowid

        # Update marks in DB
        for subj, sc in payload.scores.items():
            clamped = max(0.0, min(100.0, float(sc)))
            res = conn.execute(
                """
                UPDATE marks SET student_name = ?, student_code = ?, student_user_id = ?, score = ?
                WHERE sheet_id = ? AND UPPER(student_code) = UPPER(?) AND subject = ?
                """,
                (payload.student_name.strip(), new_code, s_uid, clamped, sheet_id, student_code, subj),
            )
            if res.rowcount == 0:
                conn.execute(
                    """
                    INSERT INTO marks (sheet_id, class_id, exam_name, semester, student_code, student_name, student_user_id, subject, score, max_score)
                    SELECT id, class_id, exam_name, semester, ?, ?, ?, ?, ?, 100 FROM grade_sheets WHERE id = ?
                    """,
                    (new_code, payload.student_name.strip(), s_uid, subj, clamped, sheet_id),
                )

        # Update attendance if provided
        if payload.total_days is not None and payload.attended_days is not None:
            tot_d = max(int(payload.total_days), 1)
            att_d = max(0, min(int(payload.attended_days), tot_d))
            pct = round((att_d / tot_d) * 100.0, 2)
            conn.execute(
                """
                INSERT INTO attendance (class_id, student_code, student_name, total_days, attended_days, percentage)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (sheet["class_id"], new_code, payload.student_name.strip(), tot_d, att_d, pct),
            )

    updated_summary = _recompute_sheet_from_marks(sheet_id)
    log_audit(user["id"], "TEACHER_EDIT_SHEET_STUDENT", "grade_sheet", sheet_id, {"student_code": new_code})
    return {"message": "Student marks & login updated.", "summary": updated_summary}


@app.delete("/api/sheets/{sheet_id}/students/{student_code}")
def teacher_delete_sheet_student(
    sheet_id: str,
    student_code: str,
    user: dict = Depends(require_roles("teacher", "admin")),
):
    """Remove a student row from the uploaded grade sheet and recompute analytics."""
    with get_db() as conn:
        res = conn.execute(
            "DELETE FROM marks WHERE sheet_id = ? AND UPPER(student_code) = UPPER(?)",
            (sheet_id, student_code),
        )
        if res.rowcount == 0:
            raise HTTPException(status_code=404, detail="Student not found in this grade sheet.")
    updated_summary = _recompute_sheet_from_marks(sheet_id)
    log_audit(user["id"], "TEACHER_DELETE_SHEET_STUDENT", "grade_sheet", sheet_id, {"student_code": student_code})
    return {"message": "Student removed from grade sheet.", "summary": updated_summary}


@app.post("/api/upload")
async def upload_grade_sheet(
    file: UploadFile = File(...),
    exam_name: str = Form(default="Midterm Exam"),
    semester: str = Form(default="Semester 1"),
    pass_mark: int = Form(default=40),
    class_id: int | None = Form(default=None),
    user: dict = Depends(require_permission("can_upload_sheets")),
):
    raw = await file.read()
    try:
        df, code_col, name_col, subject_cols = parse_grade_file(raw, file.filename or "sheet.csv")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return _persist_grade_sheet(
        df, code_col, name_col, subject_cols,
        title=file.filename or exam_name,
        exam_name=exam_name,
        semester=semester,
        pass_mark=pass_mark,
        class_id=class_id,
        uploaded_by=user["id"],
    )


@app.post("/api/sample")
def load_sample_data(
    pass_mark: int = Query(default=40, ge=1, le=99),
    user: dict = Depends(require_roles("teacher", "admin")),
):
    grades_path = SAMPLE_DIR / "sample_grades.csv"
    att_path = SAMPLE_DIR / "sample_attendance.csv"
    if not grades_path.exists():
        raise HTTPException(status_code=404, detail="Sample dataset not found.")

    df, code_col, name_col, subject_cols = parse_grade_file(grades_path.read_bytes(), grades_path.name)
    res = _persist_grade_sheet(
        df, code_col, name_col, subject_cols,
        title="Sample Class Grades",
        exam_name="Midterm Assessment",
        semester="Semester 1",
        pass_mark=pass_mark,
        class_id=1,
        uploaded_by=user["id"],
    )

    if att_path.exists():
        att_records = parse_attendance_file(att_path.read_bytes(), att_path.name)
        with get_db() as conn:
            for rec in att_records:
                conn.execute(
                    """
                    INSERT INTO attendance (class_id, student_code, student_name, total_days, attended_days, percentage)
                    VALUES (1, ?, ?, ?, ?, ?)
                    """,
                    (rec["student_code"], rec["student_name"], rec["total_days"], rec["attended_days"], rec["percentage"]),
                )
    return res


@app.post("/api/sheets/{sheet_id}/subjects")
def teacher_add_subject_to_sheet(
    sheet_id: str,
    payload: SheetSubjectAddRequest,
    user: dict = Depends(require_roles("teacher", "admin")),
):
    """Add a new subject column to every student in an uploaded grade sheet."""
    subj = payload.subject_name.strip()
    score_val = max(0.0, min(100.0, float(payload.default_score)))
    with get_db() as conn:
        sheet = conn.execute("SELECT id, class_id, exam_name, semester FROM grade_sheets WHERE id = ?", (sheet_id,)).fetchone()
        if not sheet:
            raise HTTPException(status_code=404, detail="Grade sheet not found.")
        exists = conn.execute(
            "SELECT 1 FROM marks WHERE sheet_id = ? AND LOWER(subject) = LOWER(?) LIMIT 1",
            (sheet_id, subj),
        ).fetchone()
        if exists:
            raise HTTPException(status_code=409, detail=f"Subject '{subj}' already exists in this sheet.")
        students = conn.execute(
            "SELECT DISTINCT student_code, student_name, student_user_id FROM marks WHERE sheet_id = ?",
            (sheet_id,),
        ).fetchall()
        for stu in students:
            conn.execute(
                """
                INSERT INTO marks (sheet_id, class_id, exam_name, semester, student_code, student_name, student_user_id, subject, score, max_score)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 100)
                """,
                (sheet_id, sheet["class_id"], sheet["exam_name"], sheet["semester"], stu["student_code"], stu["student_name"], stu["student_user_id"], subj, score_val),
            )
    updated_summary = _recompute_sheet_from_marks(sheet_id)
    log_audit(user["id"], "ADD_SUBJECT", "grade_sheet", sheet_id, {"subject": subj})
    return {"message": f"Subject '{subj}' added.", "summary": updated_summary}


@app.patch("/api/sheets/{sheet_id}/subjects")
def teacher_rename_subject_in_sheet(
    sheet_id: str,
    payload: SheetSubjectRenameRequest,
    user: dict = Depends(require_roles("teacher", "admin")),
):
    """Rename an existing subject across an entire grade sheet."""
    old_n = payload.old_name.strip()
    new_n = payload.new_name.strip()
    with get_db() as conn:
        res = conn.execute(
            "UPDATE marks SET subject = ? WHERE sheet_id = ? AND LOWER(subject) = LOWER(?)",
            (new_n, sheet_id, old_n),
        )
        if res.rowcount == 0:
            raise HTTPException(status_code=404, detail=f"Subject '{old_n}' not found in this sheet.")
    updated_summary = _recompute_sheet_from_marks(sheet_id)
    log_audit(user["id"], "RENAME_SUBJECT", "grade_sheet", sheet_id, {"old": old_n, "new": new_n})
    return {"message": f"Renamed '{old_n}' to '{new_n}'.", "summary": updated_summary}


@app.get("/api/attendance")
def list_latest_attendance(class_id: int | None = None, user: dict = Depends(require_roles("teacher", "admin"))):
    """Return latest attendance record per student, optionally filtered by class_id."""
    with get_db() as conn:
        if class_id is not None:
            rows = conn.execute(
                """
                SELECT a.student_code, a.student_name, a.total_days, a.attended_days, a.percentage, a.recorded_at
                FROM attendance a
                INNER JOIN (
                    SELECT UPPER(student_code) AS sc, MAX(id) AS max_id
                    FROM attendance
                    WHERE class_id = ?
                    GROUP BY UPPER(student_code)
                ) latest ON a.id = latest.max_id
                ORDER BY a.student_code ASC
                """,
                (class_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT a.student_code, a.student_name, a.total_days, a.attended_days, a.percentage, a.recorded_at
                FROM attendance a
                INNER JOIN (
                    SELECT UPPER(student_code) AS sc, MAX(id) AS max_id
                    FROM attendance
                    GROUP BY UPPER(student_code)
                ) latest ON a.id = latest.max_id
                ORDER BY a.student_code ASC
                """
            ).fetchall()
    return {"records": [dict(r) | {"low_attendance": r["percentage"] < 75.0} for r in rows]}


@app.patch("/api/attendance/{student_code}")
def update_student_attendance(
    student_code: str,
    payload: AttendanceUpdateRequest,
    user: dict = Depends(require_roles("teacher", "admin")),
):
    """Create or update a student's attendance record and recalculate percentage."""
    tot_d = max(int(payload.total_days), 1)
    att_d = max(0, min(int(payload.attended_days), tot_d))
    pct = round((att_d / tot_d) * 100.0, 2)
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO attendance (class_id, student_code, student_name, total_days, attended_days, percentage)
            VALUES (1, ?, ?, ?, ?, ?)
            """,
            (student_code.strip(), payload.student_name.strip(), tot_d, att_d, pct),
        )
    log_audit(user["id"], "UPDATE_ATTENDANCE", "attendance", student_code, {"percentage": pct})
    return {"student_code": student_code, "total_days": tot_d, "attended_days": att_d, "percentage": pct}


@app.post("/api/attendance/upload")
async def upload_attendance(
    file: UploadFile = File(...),
    class_id: int | None = Form(default=None),
    user: dict = Depends(require_roles("teacher", "admin")),
):
    raw = await file.read()
    try:
        records = parse_attendance_file(raw, file.filename or "attendance.csv")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    low_list = []
    with get_db() as conn:
        user_map = {
            (r["student_code"] or "").upper(): r["id"]
            for r in conn.execute("SELECT id, student_code FROM users WHERE role = 'student' AND student_code IS NOT NULL").fetchall()
        }
        for rec in records:
            conn.execute(
                """
                INSERT INTO attendance (class_id, student_code, student_name, total_days, attended_days, percentage)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (class_id, rec["student_code"], rec["student_name"], rec["total_days"], rec["attended_days"], rec["percentage"]),
            )
            if rec["low_attendance"]:
                low_list.append(rec)
                s_uid = user_map.get(rec["student_code"].upper())
                if s_uid:
                    create_notification(
                        s_uid,
                        "Low Attendance Alert",
                        f"Your attendance is {rec['percentage']}%, which is below the 75% minimum requirement.",
                        "warning",
                    )

    log_audit(user["id"], "UPLOAD_ATTENDANCE", "attendance", str(len(records)), {"low_count": len(low_list)})
    return {"uploaded_count": len(records), "low_attendance_count": len(low_list), "low_attendance_alerts": low_list}


@app.put("/api/classes/{class_id}/grading")
def update_grading_config(
    class_id: int,
    payload: GradingConfigRequest,
    user: dict = Depends(require_roles("teacher", "admin")),
):
    with get_db() as conn:
        res = conn.execute(
            "UPDATE classes SET grading_config_json = ? WHERE id = ?",
            (json.dumps(payload.model_dump()), class_id),
        )
        if res.rowcount == 0:
            raise HTTPException(status_code=404, detail="Class not found.")
    log_audit(user["id"], "UPDATE_GRADING_CONFIG", "class", str(class_id), payload.model_dump())
    return {"message": "Custom grading configuration saved."}


# ---------------------------------------------------------------------------
# Analytics, Heatmap, Leaderboard, Predictions & Parent Portal
# ---------------------------------------------------------------------------
@app.get("/api/sheets")
def list_grade_sheets(class_id: int | None = None, user: dict = Depends(get_current_user)):
    with get_db() as conn:
        if class_id is not None:
            rows = conn.execute(
                """
                SELECT id, class_id, title, exam_name, semester, pass_mark, created_at
                FROM grade_sheets
                WHERE class_id = ?
                ORDER BY created_at DESC, rowid DESC
                """,
                (class_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, class_id, title, exam_name, semester, pass_mark, created_at
                FROM grade_sheets
                ORDER BY created_at DESC, rowid DESC
                """
            ).fetchall()
    return {"sheets": [dict(r) for r in rows]}


@app.delete("/api/sheets/{sheet_id}")
def delete_grade_sheet(sheet_id: str, user: dict = Depends(require_roles("teacher", "admin"))):
    """Delete an uploaded grade sheet."""
    with get_db() as conn:
        res = conn.execute("DELETE FROM grade_sheets WHERE id = ?", (sheet_id,))
        if res.rowcount == 0:
            raise HTTPException(status_code=404, detail="Grade sheet not found.")
    log_audit(user["id"], "DELETE_GRADE_SHEET", "grade_sheet", sheet_id, {})
    return {"message": "Grade sheet deleted."}


@app.get("/api/analytics/{sheet_id}")
def get_sheet_analytics(sheet_id: str, user: dict = Depends(get_current_user)):
    with get_db() as conn:
        if sheet_id == "latest":
            row = conn.execute("SELECT * FROM grade_sheets ORDER BY created_at DESC LIMIT 1").fetchone()
        else:
            row = conn.execute("SELECT * FROM grade_sheets WHERE id = ?", (sheet_id,)).fetchone()
    if not row:
        return {"empty": True, "message": "No grade sheet uploaded yet."}

    summary = json.loads(row["summary_json"])
    perms = user.get("permissions", {})
    role = user["role"]

    # Role-based filtering & leaderboard privacy
    if role == "student":
        my_code = (user.get("student_code") or "").upper()
        my_name = (user.get("full_name") or "").strip().lower()
        my_stu = next(
            (
                s for s in summary["students"]
                if (my_code and s["student_code"].upper() == my_code)
                or (my_name and s["student_name"].strip().lower() == my_name)
            ),
            None,
        )
        my_att = None
        if my_stu:
            with get_db() as conn:
                att_row = conn.execute(
                    "SELECT total_days, attended_days, percentage FROM attendance WHERE UPPER(student_code) = UPPER(?) ORDER BY id DESC LIMIT 1",
                    (my_stu["student_code"],),
                ).fetchone()
                if att_row:
                    my_att = dict(att_row)
        return {
            "empty": False,
            "sheet_id": row["id"],
            "exam_name": row["exam_name"],
            "semester": row["semester"],
            "pass_mark": row["pass_mark"],
            "my_record": my_stu,
            "my_attendance": my_att,
            "summary": {
                "kpis": summary["kpis"],
                "students": [my_stu] if my_stu else [],
                "subjects": [],
                "distribution": [],
                "heatmap": [],
                "leaderboard": [],
            },
        }

    if role == "parent" and not perms.get("can_view_all_students", False):
        summary["heatmap"] = []
        linked_codes = {s["student_code"].upper() for s in get_linked_students_for_parent(user["id"]) if s.get("student_code")}
        summary["students"] = [s for s in summary["students"] if s["student_code"].upper() in linked_codes]

    if role != "admin" and not perms.get("can_view_leaderboard", True):
        summary["leaderboard"] = []
    elif role != "admin" and perms.get("leaderboard_anonymized", False):
        my_code = (user.get("student_code") or "").upper()
        summary["leaderboard"] = [
            {
                **s,
                "student_name": s["student_name"] if s["student_code"].upper() == my_code else f"Student #{s['rank']}",
                "student_code": s["student_code"] if s["student_code"].upper() == my_code else f"***{s['rank']}",
            }
            for s in summary["leaderboard"]
        ]

    if role != "admin" and not perms.get("can_view_subject_gaps", True):
        summary["subjects"] = []

    att_corr = compute_attendance_correlation(row["id"])
    predictions = compute_class_predictions(row["id"]) if role in ("admin", "teacher") else None

    return {
        "empty": False,
        "sheet_id": row["id"],
        "exam_name": row["exam_name"],
        "semester": row["semester"],
        "pass_mark": row["pass_mark"],
        "summary": summary,
        "attendance": att_corr,
        "predictions": predictions,
    }


@app.get("/api/student/progress")
def get_student_progress(student_code: str | None = None, user: dict = Depends(get_current_user)):
    target_code = student_code
    if user["role"] == "student":
        target_code = user.get("student_code")
        if not target_code:
            return {"student_code": None, "exams": [], "subject_improvements": [], "prediction": None}
    elif user["role"] == "parent":
        linked = get_linked_students_for_parent(user["id"])
        allowed_codes = {s["student_code"].upper(): s["student_code"] for s in linked if s.get("student_code")}
        if not target_code or target_code.upper() not in allowed_codes:
            raise HTTPException(status_code=403, detail="Access denied: You can only view linked children.")
        target_code = allowed_codes[target_code.upper()]
    elif not target_code:
        raise HTTPException(status_code=400, detail="student_code is required.")

    return compute_student_progress_and_prediction(target_code)


@app.get("/api/parent/children")
def get_parent_children(user: dict = Depends(require_roles("parent", "admin"))):
    children = get_linked_students_for_parent(user["id"])
    enriched = []
    for child in children:
        code = child.get("student_code")
        progress = compute_student_progress_and_prediction(code) if code else {"exams": [], "prediction": None}
        with get_db() as conn:
            att = (
                conn.execute(
                    "SELECT percentage, attended_days, total_days FROM attendance WHERE UPPER(student_code) = UPPER(?) ORDER BY recorded_at DESC LIMIT 1",
                    (code,),
                ).fetchone()
                if code
                else None
            )
        att_data = dict(att) if att else None
        alerts = []
        if att_data and att_data["percentage"] < 75.0:
            alerts.append(f"Low Attendance Alert: {att_data['percentage']}% (below 75%)")
        if progress.get("prediction", {}).get("at_risk"):
            alerts.append("Academic Risk Alert: Recent performance trend indicates additional support needed (Estimate).")
        enriched.append({**child, "progress": progress, "attendance": att_data, "alerts": alerts})
    return {"children": enriched}


# ---------------------------------------------------------------------------
# PDF & Excel Reports
# ---------------------------------------------------------------------------
@app.get("/api/reports/{sheet_id}/excel")
def download_class_excel(sheet_id: str, user: dict = Depends(require_roles("teacher", "admin"))):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM grade_sheets WHERE id = ?", (sheet_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Grade sheet not found.")
    summary = json.loads(row["summary_json"])
    att_corr = compute_attendance_correlation(sheet_id)
    xlsx_bytes = generate_class_excel_report(dict(row), summary, att_corr)
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="SmartMarks_{sheet_id}.xlsx"'},
    )


@app.get("/api/reports/{sheet_id}/pdf")
def download_class_pdf(sheet_id: str, user: dict = Depends(require_roles("teacher", "admin"))):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM grade_sheets WHERE id = ?", (sheet_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Grade sheet not found.")
    summary = json.loads(row["summary_json"])
    pdf_bytes = generate_class_pdf_report(dict(row), summary)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="SmartMarks_Class_{sheet_id}.pdf"'},
    )


@app.get("/api/reports/{sheet_id}/student/{student_code}/pdf")
def download_student_pdf(sheet_id: str, student_code: str, user: dict = Depends(get_current_user)):
    if user["role"] == "student" and (user.get("student_code") or "").upper() != student_code.upper():
        raise HTTPException(status_code=403, detail="Students can only download their own report card.")
    if user["role"] == "parent":
        linked_codes = {s["student_code"].upper() for s in get_linked_students_for_parent(user["id"]) if s.get("student_code")}
        if student_code.upper() not in linked_codes:
            raise HTTPException(status_code=403, detail="Parents can only download linked children's report cards.")

    with get_db() as conn:
        row = conn.execute("SELECT * FROM grade_sheets WHERE id = ?", (sheet_id,)).fetchone()
        att = conn.execute(
            "SELECT percentage FROM attendance WHERE UPPER(student_code) = UPPER(?) ORDER BY recorded_at DESC LIMIT 1",
            (student_code,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Grade sheet not found.")
    summary = json.loads(row["summary_json"])
    stu = next((s for s in summary["students"] if s["student_code"].upper() == student_code.upper()), None)
    if not stu:
        raise HTTPException(status_code=404, detail="Student not found in this grade sheet.")

    pdf_bytes = generate_student_pdf_report(dict(row), stu, att["percentage"] if att else None)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="ReportCard_{student_code}.pdf"'},
    )


# ---------------------------------------------------------------------------
# Study Planner, Practice Questions & What-If Calculator
# ---------------------------------------------------------------------------
@app.get("/api/planner/latest")
def get_latest_study_plan(user: dict = Depends(get_current_user)):
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM study_plans WHERE student_user_id = ? ORDER BY created_at DESC LIMIT 1",
            (user["id"],),
        ).fetchone()
    if not row:
        return {"plan": None}
    return {
        "plan": {
            "id": row["id"],
            "weak_subjects": json.loads(row["weak_subjects_json"]),
            "tasks": json.loads(row["schedule_json"]),
            "completion_pct": row["completion_pct"],
        }
    }


@app.post("/api/planner/generate")
def api_generate_study_plan(payload: StudyPlanGenerateRequest, user: dict = Depends(get_current_user)):
    target_code = payload.student_code or user.get("student_code")
    with get_db() as conn:
        if payload.sheet_id:
            row = conn.execute("SELECT id, summary_json FROM grade_sheets WHERE id = ?", (payload.sheet_id,)).fetchone()
        else:
            row = conn.execute("SELECT id, summary_json FROM grade_sheets ORDER BY created_at DESC LIMIT 1").fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="No grade sheet available to build a study plan.")

    summary = json.loads(row["summary_json"])
    student_rec = None
    if target_code:
        student_rec = next((s for s in summary["students"] if s["student_code"].upper() == target_code.upper()), None)
    if not student_rec:
        student_rec = {
            "student_name": user["full_name"],
            "scores": {s["subject"]: s["mean"] for s in summary.get("subjects", [])},
            "weak_subjects": [s["subject"] for s in summary.get("subjects", [])[:2]],
        }

    plan = generate_study_plan(user["id"], student_rec, row["id"], payload.language)
    return {"plan": plan}


@app.patch("/api/planner/{plan_id}/task")
def api_toggle_study_task(plan_id: int, payload: StudyTaskToggleRequest, user: dict = Depends(get_current_user)):
    updated = toggle_study_task(plan_id, user["id"], payload.task_id, payload.completed)
    if not updated:
        raise HTTPException(status_code=404, detail="Study plan not found.")
    return {"plan": updated}


@app.post("/api/practice-questions")
def api_practice_questions(payload: PracticeQuestionsRequest, user: dict = Depends(get_current_user)):
    subject = payload.subject
    if not subject:
        with get_db() as conn:
            row = conn.execute("SELECT summary_json FROM grade_sheets ORDER BY created_at DESC LIMIT 1").fetchone()
        if row:
            summary = json.loads(row["summary_json"])
            subject = summary.get("kpis", {}).get("weakest_subject", "Mathematics")
        else:
            subject = "Mathematics"
    return generate_practice_questions(subject, payload.count, payload.language)


@app.post("/api/what-if")
def api_what_if(payload: WhatIfRequest, user: dict = Depends(get_current_user)):
    return calculate_what_if(
        payload.current_scores,
        payload.projected_scores,
        payload.max_score_per_subject,
        payload.pass_mark,
    )


# ---------------------------------------------------------------------------
# Multilingual Text Chatbot & Gemini Live Voice WebSocket
# ---------------------------------------------------------------------------
@app.get("/api/chat/history")
def api_chat_history(user: dict = Depends(get_current_user)):
    return {"messages": get_user_chat_history(user["id"])}


@app.post("/api/chat")
def api_chat(payload: ChatRequest, user: dict = Depends(require_permission("can_use_text_chat"))):
    linked_codes = (
        [s["student_code"] for s in get_linked_students_for_parent(user["id"]) if s.get("student_code")]
        if user["role"] == "parent"
        else None
    )
    return generate_chat_reply(user, payload.message, payload.sheet_id, payload.language, linked_codes, voice_mode=False)


@app.post("/api/voice-chat")
def api_voice_chat(payload: ChatRequest, user: dict = Depends(require_permission("can_use_live_voice"))):
    """Fast conversational voice endpoint (Gemini 4 Hydrogen with thinking_budget=0 for low latency)."""
    linked_codes = (
        [s["student_code"] for s in get_linked_students_for_parent(user["id"]) if s.get("student_code")]
        if user["role"] == "parent"
        else None
    )
    return generate_chat_reply(user, payload.message, payload.sheet_id, payload.language, linked_codes, voice_mode=True)


@app.post("/api/voice-chat-stream")
def api_voice_chat_stream(payload: ChatRequest, user: dict = Depends(require_permission("can_use_live_voice"))):
    """Streaming NDJSON voice endpoint for instant first-sentence speech playback."""
    linked_codes = (
        [s["student_code"] for s in get_linked_students_for_parent(user["id"]) if s.get("student_code")]
        if user["role"] == "parent"
        else None
    )
    return StreamingResponse(
        generate_voice_stream(user, payload.message, payload.sheet_id, payload.language, linked_codes),
        media_type="application/x-ndjson",
    )


@app.websocket("/ws/live/{session_id}")
async def ws_live_voice(
    websocket: WebSocket,
    session_id: str,
    lang: str = Query(default="English"),
    token: str = Query(default=""),
):
    await handle_live_voice_ws(websocket, session_id, lang=lang, token=token)


# ---------------------------------------------------------------------------
# Notifications
# ---------------------------------------------------------------------------
@app.get("/api/notifications")
def api_notifications(user: dict = Depends(get_current_user)):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM notifications WHERE user_id = ? ORDER BY created_at DESC, id DESC LIMIT 30",
            (user["id"],),
        ).fetchall()
    return {"notifications": [dict(r) | {"is_read": bool(r["is_read"])} for r in rows]}


@app.patch("/api/notifications/{notif_id}/read")
def api_mark_notification_read(notif_id: int, user: dict = Depends(get_current_user)):
    with get_db() as conn:
        conn.execute("UPDATE notifications SET is_read = 1 WHERE id = ? AND user_id = ?", (notif_id, user["id"]))
    return {"message": "Marked as read."}
