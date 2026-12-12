"""Multilingual Gemini text chatbot grounded in RAG chunks and exact Pandas analytics."""

import json
import os
import re
from typing import Any, Iterator
from backend.database import get_db
from backend.rag import retrieve_rag_context

OFF_TOPIC_REFUSAL = (
    "I can only help with SmartMarks AI features (uploading marks/attendance, adding classes/subjects, "
    "and analyzing student grades & percentages). Please ask a question about SmartMarks AI or your marks."
)

_CODE_OR_OFFTOPIC_RE = re.compile(
    r"\b(if[\s-]*else|for\s+loop|while\s+loop|write\s+(a\s+)?(program|code|script|essay|story|poem)|"
    r"python\s+code|java\s+code|c\+\+|javascript|html|css|sql\s+query|algorithm|factorial|fibonacci|"
    r"prime\s+number|palindrome|sort\s+array|joke|recipe|weather)\b",
    re.IGNORECASE,
)


def is_off_topic_query(message: str) -> bool:
    """Block programming/coding or off-topic requests that are unrelated to student marks."""
    return bool(_CODE_OR_OFFTOPIC_RE.search(message or ""))

_GENAI_CLIENT = None


def _get_genai_client(api_key: str):
    global _GENAI_CLIENT
    if _GENAI_CLIENT is None:
        from google import genai
        _GENAI_CLIENT = genai.Client(api_key=api_key)
    return _GENAI_CLIENT


def save_chat_message(
    user_id: int,
    sheet_id: str | None,
    sender: str,
    mode: str,
    language: str,
    message: str,
) -> None:
    """Persist a single chat or voice transcript message per user."""
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO chat_history (user_id, sheet_id, sender, mode, language, message)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (user_id, sheet_id, sender, mode, language, message),
        )


def get_user_chat_history(user_id: int, limit: int = 80) -> list[dict[str, Any]]:
    """Fetch the logged-in user's previous chat messages."""
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT id, sheet_id, sender, mode, language, message, created_at
            FROM chat_history
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (user_id, limit),
        ).fetchall()
    return [dict(r) for r in reversed(rows)]


WEBSITE_GUIDE = (
    "=== SMARTMARKS AI WEBSITE & HOW-TO GUIDE ===\n"
    "- Classrooms: Teachers/Admins can create classrooms (Code e.g. 001, Degree, Dept, Semester) via '+ Class' in the topbar and switch classrooms using the Class Selector.\n"
    "- Upload Marks (CSV/Excel): Go to 'Upload & Students' tab -> select Exam Type (Midterm, Half-Yearly, Quarterly, Model, End-Semester), Semester, Pass Mark -> drop/select your .csv or .xlsx file -> click 'Upload & Analyze Marks'. Students in the file are auto-registered.\n"
    "- Edit Marks, Subjects, Passwords & Attendance: Go to 'Subject Heatmap' tab -> click 'Edit' on any student row to update their Name, Student Code, Login Email, Password, Attended/Total Days, and Subject Marks. Use '+ Add Subject' or 'Rename Subject' at the top of the Heatmap to manage subjects.\n"
    "- Manage Students & Attendance: Under 'Upload & Students', teachers can register individual students, bulk-import rosters, upload attendance CSVs, and edit attendance %.\n"
    "- Reports: Click 'Class PDF' or 'Class Excel' in the header, or click 'PDF' next to any student in Rankings.\n"
    "- Student Portal (/student-login): Students sign in with their Student Code or Email to view only their own Total Marks, Percentage, Attendance %, and Subject-wise scores.\n"
    "- Parent Portal: Parents view only Admin-linked children's results, progress, and alerts.\n"
    "- Admin Panel (/admin): Admins manage Role Permissions, edit all Users, link Parents to Students, inspect Classrooms, and view separate User Chat Histories.\n"
)


def build_grounded_system_prompt(
    user: dict[str, Any],
    language: str,
    summary: dict[str, Any] | None,
    rag_chunks: list[str],
    linked_student_codes: list[str] | None = None,
) -> str:
    """Build a strict role-aware, language-aware system prompt grounded in exact metrics."""
    role = user["role"]
    lang_directive = (
        f"Respond naturally in {language}."
        if language and language.lower() != "auto-detect"
        else "Detect the user's language and respond in the same language."
    )

    if role == "student":
        my_code = (user.get("student_code") or "").upper()
        my_name = (user.get("full_name") or "").strip().lower()
        my_stu = None
        if summary:
            my_stu = next(
                (
                    s for s in summary.get("students", [])
                    if (my_code and s["student_code"].upper() == my_code)
                    or (my_name and s["student_name"].strip().lower() == my_name)
                ),
                None,
            )
        my_json = json.dumps(my_stu, indent=2) if my_stu else "No marks record found for this student yet."
        return (
            "You are SmartMarks AI, a strictly scoped academic marks & website help assistant.\n"
            f"{lang_directive}\n"
            f"The logged-in student is {user['full_name']} (Code: {user.get('student_code') or 'N/A'}).\n"
            "ALLOWED TOPICS: You may answer questions about THIS student's own marks, total, percentage, grade, "
            "attendance, subject scores, OR how to use the SmartMarks AI Student Portal.\n"
            "RESTRICTIONS: If the user asks for programming code (if-else, Python, Java, etc.) or anything unrelated to "
            f"SmartMarks AI or their marks, REFUSE in one sentence: '{OFF_TOPIC_REFUSAL}'\n"
            "Do NOT reveal any other student's marks or class rankings.\n\n"
            f"=== THIS STUDENT'S EXACT MARKS ===\n{my_json}\n"
        )
    elif role == "parent":
        codes = ", ".join(linked_student_codes or []) or "none linked"
        privacy_note = (
            f"The user is a PARENT ({user['full_name']}). Only discuss their linked children (codes: {codes}) "
            "and general class averages. Never reveal other students' personal scores."
        )
    else:
        privacy_note = f"The user is a {role.upper()} ({user['full_name']}) with full class analytics access."

    kpis_str = json.dumps(summary.get("kpis", {}), indent=2) if summary else "No grade sheet uploaded yet."
    subjects_str = json.dumps(summary.get("subjects", []), indent=2) if summary else "[]"
    rag_block = "\n".join(f"- {c}" for c in rag_chunks) if rag_chunks else "No RAG chunks available."

    return (
        "You are SmartMarks AI, a helpful academic analytics & platform assistant.\n"
        f"{lang_directive}\n"
        f"{privacy_note}\n"
        "ALLOWED TOPICS:\n"
        "1. Answering questions about the uploaded student marks, grades, percentages, pass rates, subject gaps, attendance, and performance trends.\n"
        "2. Explaining how to use SmartMarks AI features (how to upload CSV/Excel files, add/edit marks, add subjects, manage classrooms, edit attendance, export PDF/Excel, or use Student/Parent/Admin portals) using the Website Guide below.\n"
        "3. Brief friendly greetings (e.g., 'Hi! How can I help you with your class marks or SmartMarks AI today?').\n"
        "STRICT RESTRICTIONS:\n"
        "- NEVER write programming code (no if-else, Python, Java, C++, HTML, SQL, etc.) and NEVER answer general/unrelated trivia.\n"
        f"- If asked for coding or unrelated topics, reply ONLY with: '{OFF_TOPIC_REFUSAL}'\n"
        "- Use ONLY the exact computed numbers below. Never invent or guess marks.\n\n"
        f"{WEBSITE_GUIDE}\n"
        f"=== COMPUTED CLASS KPIs ===\n{kpis_str}\n\n"
        f"=== SUBJECT STATS & GAPS ===\n{subjects_str}\n\n"
        f"=== RETRIEVED RAG CONTEXT ===\n{rag_block}\n"
    )


def _prepare_chat_context(
    user: dict[str, Any],
    message: str,
    sheet_id: str | None,
    language: str,
    linked_student_codes: list[str] | None,
    use_embeddings: bool = True,
) -> tuple[str | None, dict[str, Any] | None, list[str]]:
    summary = None
    rag_chunks: list[str] = []
    if sheet_id == "latest":
        sheet_id = None

    with get_db() as conn:
        if sheet_id:
            row = conn.execute("SELECT summary_json FROM grade_sheets WHERE id = ?", (sheet_id,)).fetchone()
        else:
            row = conn.execute("SELECT id, summary_json FROM grade_sheets ORDER BY created_at DESC LIMIT 1").fetchone()
            if row:
                sheet_id = row["id"]
        if row:
            summary = json.loads(row["summary_json"])

    if sheet_id:
        rag_chunks = retrieve_rag_context(sheet_id, message, top_k=12, use_embeddings=use_embeddings)
        if summary and user["role"] in ("admin", "teacher") and len(summary.get("students", [])) <= 40:
            all_stu_lines = [
                f"{s['student_name']} ({s['student_code']}): Avg {s['average']}%, Grade {s['grade']}, Rank #{s['rank']}, Weak: {', '.join(s['weak_subjects']) or 'None'}"
                for s in summary["students"]
            ]
            rag_chunks = list(dict.fromkeys([*rag_chunks, *all_stu_lines]))
    return sheet_id, summary, rag_chunks


def generate_voice_stream(
    user: dict[str, Any],
    message: str,
    sheet_id: str | None,
    language: str = "English",
    linked_student_codes: list[str] | None = None,
) -> Iterator[str]:
    """Stream ultra-low-latency NDJSON tokens for instant sentence-by-sentence voice playback."""
    sheet_id, summary, rag_chunks = _prepare_chat_context(
        user, message, sheet_id, language, linked_student_codes, use_embeddings=False
    )
    save_chat_message(user["id"], sheet_id, "user", "voice", language, message)

    api_key = os.getenv("GEMINI_API_KEY", "")
    full_reply = ""
    if api_key and not api_key.startswith("your_"):
        try:
            from google.genai import types
            client = _get_genai_client(api_key)
            model_id = os.getenv("GEMINI_TEXT_MODEL", "gemini-4-hydrogen")
            sys_prompt = build_grounded_system_prompt(user, language, summary, rag_chunks, linked_student_codes)
            sys_prompt += (
                "\nVOICE MODE: Answer directly in 1 to 2 short, natural spoken sentences. "
                "Do NOT use markdown, asterisks, bullets, or emojis."
            )
            cfg = types.GenerateContentConfig(
                system_instruction=sys_prompt,
                temperature=0.2,
                max_output_tokens=160,
                thinking_config=types.ThinkingConfig(thinking_budget=0),
            )
            for chunk in client.models.generate_content_stream(model=model_id, contents=message, config=cfg):
                delta = getattr(chunk, "text", None) or ""
                if delta:
                    full_reply += delta
                    yield json.dumps({"type": "delta", "text": delta}) + "\n"
        except Exception as exc:
            full_reply = _deterministic_fallback_reply(summary, rag_chunks)
            yield json.dumps({"type": "delta", "text": full_reply, "error": str(exc)}) + "\n"
    else:
        full_reply = _deterministic_fallback_reply(summary, rag_chunks)
        yield json.dumps({"type": "delta", "text": full_reply}) + "\n"

    if full_reply:
        save_chat_message(user["id"], sheet_id, "assistant", "voice", language, full_reply)
    yield json.dumps({"type": "done", "sheet_id": sheet_id, "full_text": full_reply}) + "\n"


def generate_chat_reply(
    user: dict[str, Any],
    message: str,
    sheet_id: str | None,
    language: str = "English",
    linked_student_codes: list[str] | None = None,
    voice_mode: bool = False,
) -> dict[str, Any]:
    """Generate a grounded multilingual reply using Gemini 4 Hydrogen and save history."""
    summary = None
    rag_chunks: list[str] = []

    if sheet_id == "latest":
        sheet_id = None

    with get_db() as conn:
        if sheet_id:
            row = conn.execute("SELECT summary_json FROM grade_sheets WHERE id = ?", (sheet_id,)).fetchone()
        else:
            row = conn.execute("SELECT id, summary_json FROM grade_sheets ORDER BY created_at DESC LIMIT 1").fetchone()
            if row:
                sheet_id = row["id"]
        if row:
            summary = json.loads(row["summary_json"])

    if sheet_id:
        rag_chunks = retrieve_rag_context(sheet_id, message, top_k=15)
        if summary and user["role"] in ("admin", "teacher") and len(summary.get("students", [])) <= 40:
            # Ensure all student rows are available for complete class-wide queries
            all_stu_lines = [
                f"{s['student_name']} ({s['student_code']}): Avg {s['average']}%, Grade {s['grade']}, Rank #{s['rank']}, Weak: {', '.join(s['weak_subjects']) or 'None'}"
                for s in summary["students"]
            ]
            rag_chunks = list(dict.fromkeys([*rag_chunks, *all_stu_lines]))

    save_chat_message(user["id"], sheet_id, "user", "voice" if voice_mode else "text", language, message)

    if is_off_topic_query(message):
        save_chat_message(user["id"], sheet_id, "assistant", "voice" if voice_mode else "text", language, OFF_TOPIC_REFUSAL)
        return {"reply": OFF_TOPIC_REFUSAL, "sheet_id": sheet_id, "language": language}

    api_key = os.getenv("GEMINI_API_KEY", "")
    reply_text: str | None = None

    if api_key and not api_key.startswith("your_"):
        from google.genai import types
        client = _get_genai_client(api_key)
        sys_prompt = build_grounded_system_prompt(user, language, summary, rag_chunks, linked_student_codes)
        if voice_mode:
            sys_prompt += (
                "\nVOICE MODE: Keep your answer natural, conversational, and concise (1 to 3 short spoken sentences). "
                "Do NOT use markdown bullets, asterisks, or emojis."
            )
        candidates = [os.getenv("GEMINI_TEXT_MODEL", "gemini-4-hydrogen"), "gemini-3.5-flash", "gemini-3.8-flash"]
        last_exc = None
        for model_id in dict.fromkeys(candidates):
            try:
                cfg_kwargs: dict[str, Any] = {"system_instruction": sys_prompt, "temperature": 0.3}
                if voice_mode and model_id == "gemini-4-hydrogen":
                    cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
                resp = client.models.generate_content(
                    model=model_id,
                    contents=message,
                    config=types.GenerateContentConfig(**cfg_kwargs),
                )
                if resp and resp.text:
                    reply_text = resp.text
                    break
            except Exception as exc:
                last_exc = exc
                continue
        if not reply_text:
            reply_text = (
                f"⚠️ Gemini API error ({last_exc}). Here is the deterministic summary from your sheet:\n"
                + _deterministic_fallback_reply(summary, rag_chunks)
            )
    else:
        reply_text = (
            "ℹ️ *Gemini API key is not configured in `.env` yet (showing deterministic RAG analytics summary):*\n\n"
            + _deterministic_fallback_reply(summary, rag_chunks)
        )

    save_chat_message(user["id"], sheet_id, "assistant", "voice" if voice_mode else "text", language, reply_text)
    return {"reply": reply_text, "sheet_id": sheet_id, "language": language}


def _deterministic_fallback_reply(summary: dict[str, Any] | None, rag_chunks: list[str]) -> str:
    if not summary:
        return "No grade sheet has been uploaded yet. Please upload a CSV/XLSX sheet or load the sample data first."
    k = summary.get("kpis", {})
    lines = [
        f"- **Total Students:** {k.get('total_students')}",
        f"- **Class Average:** {k.get('class_average')}%",
        f"- **Overall Pass Rate:** {k.get('overall_pass_rate')}% (Pass Mark: {k.get('pass_mark')})",
        f"- **Weakest Subject (Largest Gap):** {k.get('weakest_subject')} ({k.get('weakest_subject_avg')}%)",
    ]
    if rag_chunks:
        lines.append("\n**Relevant Records:**")
        lines.extend(f"- {c}" for c in rag_chunks[:3])
    return "\n".join(lines)
