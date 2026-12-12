"""Admin Panel router: user management, RBAC permissions, parent-child links, classes, audit logs & chat history viewer."""

import json
from fastapi import APIRouter, Depends, HTTPException, status
from backend.auth import get_role_permissions, hash_password, require_roles
from backend.database import DEFAULT_GRADING_CONFIG, get_db, log_audit
from backend.models import (
    AdminCreateUserRequest,
    AdminUpdateUserRequest,
    CreateClassRequest,
    ParentLinkRequest,
    UpdatePermissionsRequest,
)

router = APIRouter(prefix="/api/admin", tags=["Admin"])
admin_only = require_roles("admin")


@router.get("/users")
def list_users(admin: dict = Depends(admin_only)):
    """List all users with their class info and role."""
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT u.id, u.full_name, u.email, u.student_code, u.password_plain, u.role, u.is_active, u.class_id, u.created_at,
                   c.name AS class_name, c.semester AS class_semester
            FROM users u
            LEFT JOIN classes c ON u.class_id = c.id
            ORDER BY CASE u.role WHEN 'admin' THEN 0 WHEN 'teacher' THEN 1 WHEN 'student' THEN 2 ELSE 3 END, u.created_at DESC
            """
        ).fetchall()
        links = conn.execute(
            """
            SELECT psl.id, psl.parent_id, psl.student_id, p.full_name AS parent_name, s.full_name AS student_name, s.student_code
            FROM parent_student_links psl
            JOIN users p ON psl.parent_id = p.id
            JOIN users s ON psl.student_id = s.id
            ORDER BY psl.created_at DESC
            """
        ).fetchall()
    users = [dict(r) | {"is_active": bool(r["is_active"])} for r in rows]
    return {"users": users, "parent_links": [dict(l) for l in links]}


@router.post("/users", status_code=status.HTTP_201_CREATED)
def admin_create_user(payload: AdminCreateUserRequest, admin: dict = Depends(admin_only)):
    """Admin can create any user role (admin, teacher, student, parent)."""
    email = payload.email.strip().lower()
    with get_db() as conn:
        if conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone():
            raise HTTPException(status_code=409, detail="Email already exists.")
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
        new_id = cur.lastrowid
    log_audit(admin["id"], "ADMIN_CREATE_USER", "user", str(new_id), {"email": email, "role": payload.role})
    return {"id": new_id, "email": email, "role": payload.role, "message": "User created successfully."}


@router.patch("/users/{user_id}")
def admin_update_user(user_id: int, payload: AdminUpdateUserRequest, admin: dict = Depends(admin_only)):
    """Update user name, email, password, role, active status, class, or student code."""
    if user_id == admin["id"] and payload.is_active is False:
        raise HTTPException(status_code=400, detail="Admin cannot suspend their own account.")
    with get_db() as conn:
        existing = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="User not found.")

        new_name = payload.full_name.strip() if payload.full_name else existing["full_name"]
        new_email = payload.email.strip().lower() if payload.email else existing["email"]
        if new_email != existing["email"]:
            dup = conn.execute("SELECT id FROM users WHERE email = ? AND id != ?", (new_email, user_id)).fetchone()
            if dup:
                raise HTTPException(status_code=409, detail="Email is already in use by another account.")

        new_role = payload.role if payload.role is not None else existing["role"]
        new_active = int(payload.is_active) if payload.is_active is not None else existing["is_active"]
        new_class = payload.class_id if payload.class_id is not None else existing["class_id"]
        new_code = payload.student_code.strip() if payload.student_code is not None else existing["student_code"]
        new_pw_hash = hash_password(payload.password) if payload.password else existing["password_hash"]
        new_pw_plain = payload.password if payload.password else existing["password_plain"]

        conn.execute(
            """
            UPDATE users
            SET full_name = ?, email = ?, password_hash = ?, password_plain = ?, role = ?, is_active = ?, class_id = ?, student_code = ?
            WHERE id = ?
            """,
            (new_name, new_email, new_pw_hash, new_pw_plain, new_role, new_active, new_class, new_code, user_id),
        )
    details = payload.model_dump(exclude_none=True, exclude={"password"})
    if payload.password:
        details["password_updated"] = True
    log_audit(admin["id"], "ADMIN_UPDATE_USER", "user", str(user_id), details)
    return {"message": "User updated successfully."}


@router.delete("/users/{user_id}")
def admin_delete_user(user_id: int, admin: dict = Depends(admin_only)):
    """Delete a user account (cannot delete self)."""
    if user_id == admin["id"]:
        raise HTTPException(status_code=400, detail="Cannot delete your own admin account.")
    with get_db() as conn:
        res = conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        if res.rowcount == 0:
            raise HTTPException(status_code=404, detail="User not found.")
    log_audit(admin["id"], "ADMIN_DELETE_USER", "user", str(user_id), {})
    return {"message": "User deleted."}


@router.post("/parent-links", status_code=status.HTTP_201_CREATED)
def link_parent_student(payload: ParentLinkRequest, admin: dict = Depends(admin_only)):
    """Link a parent user to a student user."""
    with get_db() as conn:
        parent = conn.execute("SELECT id, role FROM users WHERE id = ?", (payload.parent_id,)).fetchone()
        student = conn.execute("SELECT id, role FROM users WHERE id = ?", (payload.student_id,)).fetchone()
        if not parent or parent["role"] != "parent":
            raise HTTPException(status_code=400, detail="Selected parent account is invalid.")
        if not student or student["role"] != "student":
            raise HTTPException(status_code=400, detail="Selected student account is invalid.")
        conn.execute(
            "INSERT OR IGNORE INTO parent_student_links (parent_id, student_id) VALUES (?, ?)",
            (payload.parent_id, payload.student_id),
        )
    log_audit(admin["id"], "LINK_PARENT_STUDENT", "parent_link", f"{payload.parent_id}->{payload.student_id}")
    return {"message": "Parent linked to student successfully."}


@router.delete("/parent-links/{link_id}")
def unlink_parent_student(link_id: int, admin: dict = Depends(admin_only)):
    """Remove a parent-student link."""
    with get_db() as conn:
        res = conn.execute("DELETE FROM parent_student_links WHERE id = ?", (link_id,))
        if res.rowcount == 0:
            raise HTTPException(status_code=404, detail="Link not found.")
    log_audit(admin["id"], "UNLINK_PARENT_STUDENT", "parent_link", str(link_id))
    return {"message": "Parent-student link removed."}


@router.get("/permissions")
def get_permissions(admin: dict = Depends(admin_only)):
    """Fetch permission matrix for teacher, student, and parent roles."""
    return {
        "teacher": get_role_permissions("teacher"),
        "student": get_role_permissions("student"),
        "parent": get_role_permissions("parent"),
    }


@router.put("/permissions")
def update_permissions(payload: UpdatePermissionsRequest, admin: dict = Depends(admin_only)):
    """Update dynamic RBAC permissions for teacher, student, and parent roles."""
    updates = {
        "teacher": payload.teacher,
        "student": payload.student,
        "parent": payload.parent,
    }
    with get_db() as conn:
        for role_name, perm in updates.items():
            conn.execute(
                """
                UPDATE role_permissions
                SET can_upload_sheets = ?, can_view_all_students = ?, can_use_text_chat = ?,
                    can_use_live_voice = ?, can_view_subject_gaps = ?, can_view_leaderboard = ?,
                    leaderboard_anonymized = ?
                WHERE role = ?
                """,
                (
                    int(perm.can_upload_sheets),
                    int(perm.can_view_all_students),
                    int(perm.can_use_text_chat),
                    int(perm.can_use_live_voice),
                    int(perm.can_view_subject_gaps),
                    int(perm.can_view_leaderboard),
                    int(perm.leaderboard_anonymized),
                    role_name,
                ),
            )
    log_audit(admin["id"], "UPDATE_PERMISSIONS", "role_permissions", "all", payload.model_dump())
    return {"message": "Permissions updated and enforced immediately."}


@router.get("/classes")
def list_classes(admin: dict = Depends(admin_only)):
    """List departments and classrooms with code, degree, semester & student counts."""
    with get_db() as conn:
        depts = [dict(r) for r in conn.execute("SELECT * FROM departments ORDER BY name").fetchall()]
        classes = [
            dict(r)
            for r in conn.execute(
                """
                SELECT c.id, c.classroom_code, c.degree, c.name, c.semester, c.grading_config_json,
                       d.name AS department_name, d.code AS department_code,
                       (SELECT COUNT(*) FROM users u WHERE u.class_id = c.id AND u.role = 'student') AS student_count,
                       (SELECT COUNT(*) FROM grade_sheets gs WHERE gs.class_id = c.id) AS exam_count
                FROM classes c
                LEFT JOIN departments d ON c.department_id = d.id
                ORDER BY c.classroom_code, d.name, c.name, c.semester
                """
            ).fetchall()
        ]
    return {"departments": depts, "classes": classes}


@router.post("/classes", status_code=status.HTTP_201_CREATED)
def create_class(payload: CreateClassRequest, admin: dict = Depends(admin_only)):
    """Create a department (if new) and classroom with code, degree & semester."""
    with get_db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO departments (name, code) VALUES (?, ?)",
            (payload.department_name.strip(), payload.department_code.strip().upper()),
        )
        dept = conn.execute(
            "SELECT id FROM departments WHERE code = ?",
            (payload.department_code.strip().upper(),),
        ).fetchone()
        cur = conn.execute(
            """
            INSERT INTO classes (department_id, classroom_code, degree, name, semester, grading_config_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                dept["id"],
                payload.classroom_code.strip(),
                payload.degree.strip(),
                payload.class_name.strip(),
                payload.semester.strip(),
                json.dumps(DEFAULT_GRADING_CONFIG),
            ),
        )
        class_id = cur.lastrowid
    log_audit(admin["id"], "CREATE_CLASS", "class", str(class_id), payload.model_dump())
    return {"id": class_id, "message": "Classroom created successfully."}


@router.get("/classes/{class_id}/overview")
def admin_class_overview(class_id: int, admin: dict = Depends(admin_only)):
    """Admin inspector: view a specific classroom's students and uploaded exams."""
    with get_db() as conn:
        cls = conn.execute(
            """
            SELECT c.id, c.classroom_code, c.degree, c.name, c.semester, d.name AS department_name
            FROM classes c LEFT JOIN departments d ON c.department_id = d.id
            WHERE c.id = ?
            """,
            (class_id,),
        ).fetchone()
        if not cls:
            raise HTTPException(status_code=404, detail="Classroom not found.")
        students = [
            dict(r)
            for r in conn.execute(
                "SELECT id, full_name, email, student_code, is_active FROM users WHERE role = 'student' AND class_id = ? ORDER BY student_code",
                (class_id,),
            ).fetchall()
        ]
        exams = [
            dict(r)
            for r in conn.execute(
                "SELECT id, exam_name, semester, pass_mark, created_at FROM grade_sheets WHERE class_id = ? ORDER BY created_at DESC",
                (class_id,),
            ).fetchall()
        ]
    return {"classroom": dict(cls), "students": students, "exams": exams}


@router.delete("/classes/{class_id}")
def admin_delete_class(class_id: int, admin: dict = Depends(admin_only)):
    """Delete a classroom."""
    with get_db() as conn:
        res = conn.execute("DELETE FROM classes WHERE id = ?", (class_id,))
        if res.rowcount == 0:
            raise HTTPException(status_code=404, detail="Classroom not found.")
    log_audit(admin["id"], "DELETE_CLASS", "class", str(class_id), {})
    return {"message": "Classroom deleted."}


@router.get("/audit-logs")
def get_audit_logs(limit: int = 100, admin: dict = Depends(admin_only)):
    """Return recent admin/teacher audit logs."""
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT a.id, a.action, a.target_type, a.target_id, a.details_json, a.created_at,
                   u.full_name AS actor_name, u.email AS actor_email, u.role AS actor_role
            FROM audit_logs a
            LEFT JOIN users u ON a.actor_id = u.id
            ORDER BY a.created_at DESC, a.id DESC
            LIMIT ?
            """,
            (min(limit, 500),),
        ).fetchall()
    return {"logs": [dict(r) for r in rows]}


@router.get("/chats/{user_id}")
def get_user_chat_history(user_id: int, admin: dict = Depends(admin_only)):
    """Admin audit viewer: fetch a specific user's separate previous chat & voice history."""
    with get_db() as conn:
        target = conn.execute(
            "SELECT id, full_name, email, role FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if not target:
            raise HTTPException(status_code=404, detail="User not found.")
        rows = conn.execute(
            """
            SELECT id, sheet_id, sender, mode, language, message, created_at
            FROM chat_history
            WHERE user_id = ?
            ORDER BY created_at ASC, id ASC
            """,
            (user_id,),
        ).fetchall()
    return {"user": dict(target), "messages": [dict(r) for r in rows]}
