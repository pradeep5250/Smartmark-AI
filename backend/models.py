"""Pydantic request and response schemas for SmartMarks AI."""

from typing import Any, Literal
from pydantic import BaseModel, Field


RoleType = Literal["admin", "teacher", "student", "parent"]


class SignupRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    email: str = Field(..., min_length=5, max_length=180)
    password: str = Field(..., min_length=4, max_length=128)
    role: Literal["teacher", "student", "parent"] = "student"
    student_code: str | None = None
    class_id: int | None = None


class LoginRequest(BaseModel):
    email: str
    password: str
    role: RoleType | None = None


class TeacherAddStudentRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    email: str = Field(..., min_length=5, max_length=180)
    password: str = Field(default="Student@123", min_length=4, max_length=128)
    student_code: str | None = None
    class_id: int | None = None


class TeacherUpdateStudentRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    email: str | None = Field(default=None, min_length=5, max_length=180)
    student_code: str | None = None
    password: str | None = Field(default=None, min_length=4, max_length=128)
    is_active: bool | None = None


class TeacherUpdateSheetStudentRequest(BaseModel):
    student_name: str = Field(..., min_length=2, max_length=120)
    new_student_code: str | None = None
    email: str | None = None
    password: str | None = Field(default=None, min_length=4, max_length=128)
    scores: dict[str, float]
    total_days: int | None = Field(default=None, ge=1)
    attended_days: int | None = Field(default=None, ge=0)


class AttendanceUpdateRequest(BaseModel):
    student_name: str = Field(..., min_length=1, max_length=120)
    total_days: int = Field(..., ge=1)
    attended_days: int = Field(..., ge=0)


class TeacherCreateClassRequest(BaseModel):
    classroom_code: str = Field(default="001", min_length=1, max_length=20)
    degree: str = Field(default="B.E.", min_length=2, max_length=40)
    class_name: str = Field(..., min_length=2, max_length=100)
    semester: str = Field(default="Semester 1", min_length=1, max_length=60)
    department_name: str = Field(default="Computer Science & Engineering", min_length=2, max_length=100)


class SheetSubjectAddRequest(BaseModel):
    subject_name: str = Field(..., min_length=1, max_length=80)
    default_score: float = Field(default=0.0, ge=0.0, le=100.0)


class SheetSubjectRenameRequest(BaseModel):
    old_name: str = Field(..., min_length=1, max_length=80)
    new_name: str = Field(..., min_length=1, max_length=80)


class AdminCreateUserRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    email: str = Field(..., min_length=5, max_length=180)
    password: str = Field(..., min_length=4, max_length=128)
    role: RoleType
    student_code: str | None = None
    class_id: int | None = None


class AdminUpdateUserRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    email: str | None = Field(default=None, min_length=5, max_length=180)
    password: str | None = Field(default=None, min_length=4, max_length=128)
    role: RoleType | None = None
    is_active: bool | None = None
    class_id: int | None = None
    student_code: str | None = None


class ParentLinkRequest(BaseModel):
    parent_id: int
    student_id: int


class PermissionSet(BaseModel):
    can_upload_sheets: bool = False
    can_view_all_students: bool = False
    can_use_text_chat: bool = True
    can_use_live_voice: bool = True
    can_view_subject_gaps: bool = True
    can_view_leaderboard: bool = True
    leaderboard_anonymized: bool = True


class UpdatePermissionsRequest(BaseModel):
    teacher: PermissionSet
    student: PermissionSet
    parent: PermissionSet


class CreateClassRequest(BaseModel):
    classroom_code: str = Field(default="001", min_length=1, max_length=20)
    degree: str = Field(default="B.E.", min_length=2, max_length=40)
    department_name: str = Field(..., min_length=2)
    department_code: str = Field(..., min_length=2, max_length=16)
    class_name: str = Field(..., min_length=2)
    semester: str = Field(default="Semester 1")


class GradingConfigRequest(BaseModel):
    pass_mark: int = Field(..., ge=1, le=99)
    scale: list[dict[str, Any]]


class ChatRequest(BaseModel):
    sheet_id: str | None = None
    message: str = Field(..., min_length=1, max_length=4000)
    language: str = "English"


class StudyPlanGenerateRequest(BaseModel):
    sheet_id: str | None = None
    student_code: str | None = None
    language: str = "English"


class StudyTaskToggleRequest(BaseModel):
    task_id: str
    completed: bool


class PracticeQuestionsRequest(BaseModel):
    sheet_id: str | None = None
    subject: str | None = None
    language: str = "English"
    count: int = Field(default=5, ge=1, le=15)


class WhatIfRequest(BaseModel):
    current_scores: dict[str, float]
    projected_scores: dict[str, float]
    max_score_per_subject: float = 100.0
    pass_mark: int = 40
