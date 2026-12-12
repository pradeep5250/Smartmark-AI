"""Comprehensive end-to-end verification tests for SmartMarks AI."""

import io
import os
import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test_smartmarks.db"
    monkeypatch.setenv("SMARTMARKS_DB_PATH", str(db_file))
    monkeypatch.setenv("ADMIN_EMAIL", "admin@smartmarks.ai")
    monkeypatch.setenv("ADMIN_PASSWORD", "Admin@123")
    monkeypatch.setenv("GEMINI_API_KEY", "your_gemini_api_key_here")

    from backend.main import app
    with TestClient(app) as c:
        yield c


def _auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_full_smartmarks_workflow(client: TestClient):
    # 1. Health & HTML Pages
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["text_model"] == "gemini-4-hydrogen"

    for page in ["/", "/login", "/student-login", "/teacher-dashboard", "/student-dashboard", "/parent-dashboard", "/admin"]:
        assert client.get(page).status_code == 200

    # 2. Admin Login
    admin_login = client.post(
        "/api/auth/login",
        json={"email": "admin@smartmarks.ai", "password": "Admin@123", "role": "admin"},
    )
    assert admin_login.status_code == 200
    admin_token = admin_login.json()["token"]

    # 3. Teacher Signup & Add Student Only + Duplicate Detection
    teacher_signup = client.post(
        "/api/auth/signup",
        json={"full_name": "Prof. Karthik", "email": "teacher@school.edu", "password": "Password123", "role": "teacher"},
    )
    assert teacher_signup.status_code == 201
    teacher_token = teacher_signup.json()["token"]

    add_stu = client.post(
        "/api/teacher/students",
        headers=_auth_header(teacher_token),
        json={"full_name": "Aarav Sharma", "email": "aarav@school.edu", "student_code": "STU001"},
    )
    assert add_stu.status_code == 201
    assert add_stu.json()["role"] == "student"
    stu_id = add_stu.json()["id"]

    # Duplicate student code rejected
    dup_stu = client.post(
        "/api/teacher/students",
        headers=_auth_header(teacher_token),
        json={"full_name": "Clone", "email": "clone@school.edu", "student_code": "STU001"},
    )
    assert dup_stu.status_code == 409

    # Bulk import with duplicate detection
    csv_bulk = b"full_name,email,student_code\nAarav Sharma,aarav@school.edu,STU001\nDivya Krishnan,divya@school.edu,STU002\n"
    bulk_res = client.post(
        "/api/teacher/students/bulk",
        headers=_auth_header(teacher_token),
        files={"file": ("students.csv", csv_bulk, "text/csv")},
    )
    assert bulk_res.status_code == 200
    assert bulk_res.json()["added_count"] == 1
    assert bulk_res.json()["duplicate_count"] == 1

    # 4. Load Sample Data & Verify Analytics + RAG + Attendance Correlation
    sample_res = client.post("/api/sample", headers=_auth_header(teacher_token))
    assert sample_res.status_code == 200
    sheet_id = sample_res.json()["sheet_id"]
    assert sample_res.json()["rag_chunks"] >= 14

    ana = client.get(f"/api/analytics/{sheet_id}", headers=_auth_header(teacher_token))
    assert ana.status_code == 200
    ana_data = ana.json()
    assert ana_data["summary"]["kpis"]["total_students"] == 12
    assert ana_data["attendance"]["correlation"] is not None
    assert ana_data["predictions"]["is_estimate"] is True

    # 5. PDF & Excel Reports
    pdf_resp = client.get(f"/api/reports/{sheet_id}/pdf", headers=_auth_header(teacher_token))
    assert pdf_resp.status_code == 200
    assert pdf_resp.content.startswith(b"%PDF")

    xlsx_resp = client.get(f"/api/reports/{sheet_id}/excel", headers=_auth_header(teacher_token))
    assert xlsx_resp.status_code == 200
    assert xlsx_resp.content.startswith(b"PK")

    # 6. Student Login (via student_code or email) & Focused Student-Only Marks View
    stu_login = client.post(
        "/api/auth/login",
        json={"email": "STU001", "password": "Student@123", "role": "student"},
    )
    assert stu_login.status_code == 200
    stu_token = stu_login.json()["token"]

    stu_ana = client.get(f"/api/analytics/{sheet_id}", headers=_auth_header(stu_token)).json()
    assert len(stu_ana["summary"]["students"]) == 1
    assert stu_ana["my_record"]["student_code"] == "STU001"
    assert stu_ana["summary"]["leaderboard"] == []

    plan = client.post(
        "/api/planner/generate",
        headers=_auth_header(stu_token),
        json={"sheet_id": sheet_id, "language": "English"},
    )
    assert plan.status_code == 200
    plan_id = plan.json()["plan"]["id"]
    first_task_id = plan.json()["plan"]["tasks"][0]["id"]

    toggled = client.patch(
        f"/api/planner/{plan_id}/task",
        headers=_auth_header(stu_token),
        json={"task_id": first_task_id, "completed": True},
    )
    assert toggled.status_code == 200
    assert toggled.json()["plan"]["completion_pct"] > 0

    whatif = client.post(
        "/api/what-if",
        headers=_auth_header(stu_token),
        json={"current_scores": {"Math": 50, "Physics": 40}, "projected_scores": {"Physics": 80}},
    )
    assert whatif.status_code == 200
    assert whatif.json()["projected_average"] == 65.0

    # 7. Parent Portal & Strict Linked-Children Privacy
    parent_signup = client.post(
        "/api/auth/signup",
        json={"full_name": "Mrs. Sharma", "email": "parent@school.edu", "password": "Password123", "role": "parent"},
    )
    assert parent_signup.status_code == 201
    parent_token = parent_signup.json()["token"]
    parent_id = parent_signup.json()["user"]["id"]

    # Unlinked child must return 403
    unlinked = client.get("/api/student/progress?student_code=STU002", headers=_auth_header(parent_token))
    assert unlinked.status_code == 403

    # Admin links parent -> STU001
    link_res = client.post(
        "/api/admin/parent-links",
        headers=_auth_header(admin_token),
        json={"parent_id": parent_id, "student_id": stu_id},
    )
    assert link_res.status_code == 201

    children_res = client.get("/api/parent/children", headers=_auth_header(parent_token))
    assert children_res.status_code == 200
    assert len(children_res.json()["children"]) == 1
    assert children_res.json()["children"][0]["student_code"] == "STU001"

    # 8. Text Chat Persistence & Admin Separate User Chat Audit
    chat_res = client.post(
        "/api/chat",
        headers=_auth_header(stu_token),
        json={"sheet_id": sheet_id, "message": "What is the weakest subject?", "language": "Tamil"},
    )
    assert chat_res.status_code == 200
    assert "reply" in chat_res.json()

    admin_audit_chat = client.get(f"/api/admin/chats/{stu_id}", headers=_auth_header(admin_token))
    assert admin_audit_chat.status_code == 200
    assert len(admin_audit_chat.json()["messages"]) == 2

    # 9. Admin Permission Matrix Enforcement
    perms = client.get("/api/admin/permissions", headers=_auth_header(admin_token)).json()
    perms["student"]["can_use_text_chat"] = False
    upd = client.put("/api/admin/permissions", headers=_auth_header(admin_token), json=perms)
    assert upd.status_code == 200

    blocked_chat = client.post(
        "/api/chat",
        headers=_auth_header(stu_token),
        json={"sheet_id": sheet_id, "message": "Hello"},
    )
    assert blocked_chat.status_code == 403

    # 10. Teacher Full Student Control (List, Edit, Delete Students Only) & Fast Voice Chat
    stu_list = client.get("/api/teacher/students", headers=_auth_header(teacher_token))
    assert stu_list.status_code == 200
    assert len(stu_list.json()["students"]) >= 2

    edit_stu = client.patch(
        f"/api/teacher/students/{stu_id}",
        headers=_auth_header(teacher_token),
        json={"full_name": "Aarav S.", "password": "NewPass@123"},
    )
    assert edit_stu.status_code == 200

    # Verify student can log in with new password
    relogin = client.post(
        "/api/auth/login",
        json={"email": "aarav@school.edu", "password": "NewPass@123", "role": "student"},
    )
    assert relogin.status_code == 200

    # Teacher cannot edit Admin/Teacher accounts via student endpoint
    teacher_id = teacher_signup.json()["user"]["id"]
    forbid_edit = client.patch(
        f"/api/teacher/students/{teacher_id}",
        headers=_auth_header(teacher_token),
        json={"full_name": "Hacked"},
    )
    assert forbid_edit.status_code == 404

    # Admin can edit Teacher account (name, email, password)
    admin_edit_teacher = client.patch(
        f"/api/admin/users/{teacher_id}",
        headers=_auth_header(admin_token),
        json={"full_name": "Prof. Karthik R.", "password": "TeacherNew@123"},
    )
    assert admin_edit_teacher.status_code == 200

    # Fast Voice Chat & Streaming Voice endpoints
    vchat = client.post(
        "/api/voice-chat",
        headers=_auth_header(teacher_token),
        json={"sheet_id": sheet_id, "message": "What is the class average?", "language": "English"},
    )
    assert vchat.status_code == 200
    assert "reply" in vchat.json()

    vstream = client.post(
        "/api/voice-chat-stream",
        headers=_auth_header(teacher_token),
        json={"sheet_id": sheet_id, "message": "Which subject is weakest?", "language": "English"},
    )
    assert vstream.status_code == 200
    assert '"type": "done"' in vstream.text

    # 11. Auto-Registered Students + Inline Edit Marks & Login + Delete from Sheet
    all_students = client.get("/api/teacher/students", headers=_auth_header(teacher_token)).json()["students"]
    assert any(s["student_code"] == "STU003" for s in all_students)

    edit_sheet_stu = client.patch(
        f"/api/sheets/{sheet_id}/students/STU003",
        headers=_auth_header(teacher_token),
        json={
            "student_name": "Karthik Raja",
            "email": "karthik.raja@school.edu",
            "password": "Karthik@123",
            "scores": {"Mathematics": 90, "Physics": 85, "Chemistry": 88, "Computer Science": 92, "English": 84},
        },
    )
    assert edit_sheet_stu.status_code == 200

    karthik_login = client.post(
        "/api/auth/login",
        json={"email": "karthik.raja@school.edu", "password": "Karthik@123", "role": "student"},
    )
    assert karthik_login.status_code == 200

    del_sheet_stu = client.delete(f"/api/sheets/{sheet_id}/students/STU011", headers=_auth_header(teacher_token))
    assert del_sheet_stu.status_code == 200
    assert del_sheet_stu.json()["summary"]["kpis"]["total_students"] == 11

    # 12. Attendance Management (List & Edit Attendance %)
    att_list = client.get("/api/attendance", headers=_auth_header(teacher_token))
    assert att_list.status_code == 200
    assert len(att_list.json()["records"]) >= 1

    att_upd = client.patch(
        "/api/attendance/STU001",
        headers=_auth_header(teacher_token),
        json={"student_name": "Aarav Sharma", "attended_days": 80, "total_days": 100},
    )
    assert att_upd.status_code == 200
    assert att_upd.json()["percentage"] == 80.0

    # 13. Strict Domain Guardrail (Off-topic / Coding queries must be refused)
    off_topic = client.post(
        "/api/chat",
        headers=_auth_header(teacher_token),
        json={"sheet_id": sheet_id, "message": "write if else program", "language": "English"},
    )
    assert off_topic.status_code == 200
    assert "only help with smartmarks ai features" in off_topic.json()["reply"].lower()
    assert "print(" not in off_topic.json()["reply"]

    # 14. Teacher & Admin Multi-Classroom Management (Code, Degree, Dept, Semester) & Add/Rename Subjects
    new_cls = client.post(
        "/api/teacher/classes",
        headers=_auth_header(teacher_token),
        json={
            "classroom_code": "002",
            "degree": "B.Tech",
            "class_name": "CSE - Section B",
            "semester": "Semester 4",
            "department_name": "Computer Science",
        },
    )
    assert new_cls.status_code == 201
    assert new_cls.json()["classroom_code"] == "002"
    cls_b_id = new_cls.json()["id"]

    admin_cls_ov = client.get(f"/api/admin/classes/{cls_b_id}/overview", headers=_auth_header(admin_token))
    assert admin_cls_ov.status_code == 200
    assert admin_cls_ov.json()["classroom"]["degree"] == "B.Tech"

    cls_b_sheets = client.get(f"/api/sheets?class_id={cls_b_id}", headers=_auth_header(teacher_token)).json()["sheets"]
    assert cls_b_sheets == []

    add_subj = client.post(
        f"/api/sheets/{sheet_id}/subjects",
        headers=_auth_header(teacher_token),
        json={"subject_name": "Biology", "default_score": 75},
    )
    assert add_subj.status_code == 200
    assert any(s["subject"] == "Biology" for s in add_subj.json()["summary"]["subjects"])

    ren_subj = client.patch(
        f"/api/sheets/{sheet_id}/subjects",
        headers=_auth_header(teacher_token),
        json={"old_name": "Biology", "new_name": "Bio-Tech"},
    )
    assert ren_subj.status_code == 200
    assert any(s["subject"] == "Bio-Tech" for s in ren_subj.json()["summary"]["subjects"])
