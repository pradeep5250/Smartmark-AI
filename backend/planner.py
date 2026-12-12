"""AI Personalized Study Planner, Practice Questions Generator & What-If Marks Calculator."""

import json
import os
from typing import Any
from backend.analyzer import assign_letter_grade
from backend.database import get_db


def _gemini_text_generate(prompt: str) -> str | None:
    """Call Gemini text model if configured; returns None if API key is placeholder/unavailable."""
    api_key = os.getenv("GEMINI_API_KEY", "")
    if not api_key or api_key.startswith("your_"):
        return None
    try:
        from google import genai
        client = genai.Client(api_key=api_key)
        model_id = os.getenv("GEMINI_TEXT_MODEL", "gemini-4-hydrogen")
        resp = client.models.generate_content(model=model_id, contents=prompt)
        return resp.text if resp and resp.text else None
    except Exception:
        return None


def generate_study_plan(
    student_user_id: int,
    student_record: dict[str, Any],
    sheet_id: str | None,
    language: str = "English",
) -> dict[str, Any]:
    """Build a personalized daily & weekly study schedule for weak subjects and persist in SQLite."""
    scores: dict[str, float] = student_record.get("scores", {})
    sorted_subjs = sorted(scores.items(), key=lambda x: x[1])
    weak_subjects = student_record.get("weak_subjects") or [s for s, _ in sorted_subjs[:2]]

    tasks: list[dict[str, Any]] = []
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

    ai_summary = _gemini_text_generate(
        f"Create 5 concise, actionable study tasks in {language} for student {student_record.get('student_name')} "
        f"whose weakest subjects are {', '.join(weak_subjects)} (scores: {scores}). "
        f"Return a JSON array of objects with keys: day, subject, topic, duration_mins."
    )

    parsed_tasks = None
    if ai_summary:
        try:
            start = ai_summary.find("[")
            end = ai_summary.rfind("]") + 1
            if start != -1 and end > start:
                parsed_tasks = json.loads(ai_summary[start:end])
        except Exception:
            parsed_tasks = None

    if parsed_tasks and isinstance(parsed_tasks, list):
        for idx, item in enumerate(parsed_tasks[:7]):
            tasks.append(
                {
                    "id": f"task_{idx + 1}",
                    "day": str(item.get("day", days[idx % 7])),
                    "subject": str(item.get("subject", weak_subjects[0] if weak_subjects else "General")),
                    "topic": str(item.get("topic", "Core concepts & past paper practice")),
                    "duration_mins": int(item.get("duration_mins", 45)),
                    "completed": False,
                }
            )
    else:
        for idx, subj in enumerate(weak_subjects or list(scores.keys())[:2]):
            tasks.append(
                {
                    "id": f"task_{idx * 2 + 1}",
                    "day": days[(idx * 2) % 7],
                    "subject": subj,
                    "topic": f"Review core fundamentals & formula sheet in {subj}",
                    "duration_mins": 45,
                    "completed": False,
                }
            )
            tasks.append(
                {
                    "id": f"task_{idx * 2 + 2}",
                    "day": days[(idx * 2 + 1) % 7],
                    "subject": subj,
                    "topic": f"Solve 15 timed practice problems in {subj}",
                    "duration_mins": 60,
                    "completed": False,
                }
            )
        tasks.append(
            {
                "id": f"task_{len(tasks) + 1}",
                "day": "Sunday",
                "subject": "Weekly Mock",
                "topic": "Full self-assessment quiz & mistake review across weak topics",
                "duration_mins": 60,
                "completed": False,
            }
        )

    with get_db() as conn:
        cur = conn.execute(
            """
            INSERT INTO study_plans (student_user_id, sheet_id, weak_subjects_json, schedule_json, completed_tasks_json, completion_pct)
            VALUES (?, ?, ?, ?, '[]', 0)
            """,
            (student_user_id, sheet_id, json.dumps(weak_subjects), json.dumps(tasks)),
        )
        plan_id = cur.lastrowid

    return {
        "id": plan_id,
        "weak_subjects": weak_subjects,
        "tasks": tasks,
        "completion_pct": 0.0,
    }


def toggle_study_task(plan_id: int, student_user_id: int, task_id: str, completed: bool) -> dict[str, Any] | None:
    """Toggle a study plan task's completion status and recalculate completion %."""
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM study_plans WHERE id = ? AND student_user_id = ?",
            (plan_id, student_user_id),
        ).fetchone()
        if not row:
            return None
        tasks = json.loads(row["schedule_json"])
        for t in tasks:
            if t["id"] == task_id:
                t["completed"] = completed
        done_ids = [t["id"] for t in tasks if t.get("completed")]
        pct = round(len(done_ids) / max(len(tasks), 1) * 100.0, 1)
        conn.execute(
            """
            UPDATE study_plans
            SET schedule_json = ?, completed_tasks_json = ?, completion_pct = ?
            WHERE id = ?
            """,
            (json.dumps(tasks), json.dumps(done_ids), pct, plan_id),
        )
    return {
        "id": plan_id,
        "weak_subjects": json.loads(row["weak_subjects_json"]),
        "tasks": tasks,
        "completion_pct": pct,
    }


def generate_practice_questions(subject: str, count: int = 5, language: str = "English") -> dict[str, Any]:
    """Generate targeted practice questions for a weak subject using Gemini (with deterministic fallback)."""
    ai_text = _gemini_text_generate(
        f"Generate {count} concise practice questions with brief hints for the academic subject '{subject}' "
        f"in {language}. Number them 1 to {count}."
    )
    if ai_text:
        return {"subject": subject, "language": language, "source": "gemini", "content": ai_text}

    fallback_lines = [
        f"1. Define the core foundational principle of {subject} and give one real-world example.",
        f"2. Solve a step-by-step numerical or analytical problem in {subject} involving boundary conditions.",
        f"3. Compare two commonly confused concepts in {subject} and list 3 key differences.",
        f"4. Identify and fix a common mistake students make when solving {subject} exam questions.",
        f"5. Summarize the top 5 high-weightage formulas or rules in {subject} from memory.",
    ]
    return {
        "subject": subject,
        "language": language,
        "source": "offline-template",
        "content": "\n".join(fallback_lines[:count]),
    }


def calculate_what_if(
    current_scores: dict[str, float],
    projected_scores: dict[str, float],
    max_score_per_subject: float = 100.0,
    pass_mark: int = 40,
) -> dict[str, Any]:
    """Deterministically compute projected average, grade, and pass status from what-if scores."""
    merged = {**current_scores, **projected_scores}
    if not merged:
        return {"projected_average": 0.0, "projected_grade": "F", "will_pass_all": False, "delta_average": 0.0}

    curr_avg = sum(current_scores.values()) / max(len(current_scores), 1) if current_scores else 0.0
    proj_avg = sum((v / max_score_per_subject) * 100.0 for v in merged.values()) / len(merged)
    will_pass = all(v >= pass_mark for v in merged.values())
    return {
        "current_average": round(curr_avg, 2),
        "projected_average": round(proj_avg, 2),
        "delta_average": round(proj_avg - curr_avg, 2),
        "projected_grade": assign_letter_grade(proj_avg),
        "will_pass_all": will_pass,
        "weak_subjects": [k for k, v in merged.items() if v < pass_mark],
    }
