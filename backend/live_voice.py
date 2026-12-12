"""Direct Gemini 4 Live Audio-to-Audio WebSocket bridge (16kHz PCM input -> 24kHz PCM output)."""

import asyncio
import json
import os
from fastapi import WebSocket, WebSocketDisconnect
from backend.auth import decode_access_token, fetch_user_by_id, get_linked_students_for_parent
from backend.chatbot import build_grounded_system_prompt, save_chat_message
from backend.database import get_db
from backend.rag import retrieve_rag_context


def _translate_to_english(client, text: str) -> str:
    """Translate non-English voice transcript to clean English for the chat UI."""
    if not text or text.isascii():
        return text
    from google.genai import types
    candidates = [os.getenv("GEMINI_TEXT_MODEL", "gemini-4-hydrogen"), "gemini-3.5-flash", "gemini-3.8-flash"]
    for model_id in dict.fromkeys(candidates):
        try:
            resp = client.models.generate_content(
                model=model_id,
                contents=f"Translate this spoken transcript into clear, natural English only (no extra notes):\n{text}",
                config=types.GenerateContentConfig(temperature=0.1, max_output_tokens=200),
            )
            if resp and resp.text:
                return resp.text.strip()
        except Exception:
            continue
    return text


async def handle_live_voice_ws(websocket: WebSocket, sheet_id: str, lang: str = "English", token: str = "") -> None:
    """Authenticate user, connect directly to Gemini 4 Live API, and stream bidirectional PCM audio."""
    await websocket.accept()

    try:
        payload = decode_access_token(token)
        user = fetch_user_by_id(int(payload["sub"]))
    except Exception:
        await websocket.send_text(json.dumps({"type": "error", "message": "Authentication required for Gemini Live."}))
        await websocket.close(code=1008)
        return

    if not user or not user["is_active"]:
        await websocket.send_text(json.dumps({"type": "error", "message": "Account inactive or not found."}))
        await websocket.close(code=1008)
        return

    if user["role"] != "admin" and not user.get("permissions", {}).get("can_use_live_voice", False):
        await websocket.send_text(json.dumps({"type": "error", "message": "Live Voice is disabled for your role by Admin."}))
        await websocket.close(code=1008)
        return

    api_key = os.getenv("GEMINI_API_KEY", "")
    if not api_key or api_key.startswith("your_"):
        await websocket.send_text(
            json.dumps({"type": "error", "message": "GEMINI_API_KEY is not set in .env. Add a valid key to use Gemini 4 Live."})
        )
        await websocket.close(code=1011)
        return

    summary = None
    classroom_overview_lines: list[str] = []
    active_sheet_id = None if sheet_id in ("latest", "none", "") else sheet_id
    with get_db() as conn:
        if active_sheet_id:
            row = conn.execute("SELECT id, summary_json FROM grade_sheets WHERE id = ?", (active_sheet_id,)).fetchone()
        else:
            row = conn.execute("SELECT id, summary_json FROM grade_sheets ORDER BY created_at DESC LIMIT 1").fetchone()
        if row:
            active_sheet_id = row["id"]
            summary = json.loads(row["summary_json"])

        if user["role"] in ("admin", "teacher"):
            cls_rows = conn.execute(
                """
                SELECT c.classroom_code, c.degree, c.name, gs.exam_name, gs.semester, gs.summary_json
                FROM grade_sheets gs
                LEFT JOIN classes c ON gs.class_id = c.id
                ORDER BY c.classroom_code, gs.created_at DESC
                """
            ).fetchall()
            for cr in cls_rows:
                ck = json.loads(cr["summary_json"]).get("kpis", {})
                classroom_overview_lines.append(
                    f"Classroom {cr['classroom_code'] or '001'} ({cr['name'] or 'Default'}, {cr['degree'] or 'B.E.'}, "
                    f"{cr['exam_name']}, {cr['semester']}): Total Students {ck.get('total_students')}, "
                    f"Class Average {ck.get('class_average')}%, Pass Rate {ck.get('overall_pass_rate')}%, "
                    f"Weakest Subject {ck.get('weakest_subject')} ({ck.get('weakest_subject_avg')}%)."
                )

    rag_chunks = retrieve_rag_context(active_sheet_id, "class overview weakest subject gaps", top_k=10, use_embeddings=False) if active_sheet_id else []
    if summary and user["role"] in ("admin", "teacher") and len(summary.get("students", [])) <= 40:
        all_stu_lines = [
            f"{s['student_name']} ({s['student_code']}): Avg {s['average']}%, Grade {s['grade']}, Rank #{s['rank']}, Weak: {', '.join(s['weak_subjects']) or 'None'}"
            for s in summary["students"]
        ]
        rag_chunks = list(dict.fromkeys([*rag_chunks, *all_stu_lines]))

    linked_codes = (
        [s["student_code"] for s in get_linked_students_for_parent(user["id"]) if s.get("student_code")]
        if user["role"] == "parent"
        else None
    )
    sys_prompt = build_grounded_system_prompt(user, lang, summary, rag_chunks, linked_codes)
    if classroom_overview_lines:
        sys_prompt += "\n=== ALL CLASSROOMS OVERVIEW ===\n" + "\n".join(classroom_overview_lines) + "\n"
    sys_prompt += (
        "\nSTRICT VOICE & LANGUAGE RULES:\n"
        "1. Automatically detect the exact language the user speaks.\n"
        "2. If the user speaks Tamil, reply ONLY in natural spoken Tamil—do NOT speak English.\n"
        "3. Match whichever language the user speaks (Tamil, Hindi, English, etc.).\n"
        "4. Analyze fast and answer directly in 1 to 2 crisp, accurate sentences with exact numbers."
    )

    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)
        model_id = os.getenv("GEMINI_LIVE_MODEL", "gemini-4-live")
        config = types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            system_instruction=types.Content(parts=[types.Part.from_text(text=sys_prompt)]),
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Aoede")
                )
            ),
        )

        save_chat_message(user["id"], active_sheet_id, "user", "voice", lang, f"[Started {model_id} Live Session]")

        async with client.aio.live.connect(model=model_id, config=config) as session:
            await websocket.send_text(json.dumps({"type": "status", "status": "connected", "model": model_id, "language": lang}))

            async def _push_english_bubble(msg_type: str, raw_text: str):
                eng = await asyncio.to_thread(_translate_to_english, client, raw_text)
                sender = "user" if msg_type == "user_transcript" else "assistant"
                save_chat_message(user["id"], active_sheet_id, sender, "voice", "English", eng)
                try:
                    await websocket.send_text(json.dumps({"type": msg_type, "text": eng}))
                except Exception:
                    pass

            async def upstream_to_client():
                in_buf = ""
                out_buf = ""
                try:
                    while True:
                        async for response in session.receive():
                            sc = getattr(response, "server_content", None)
                            if not sc:
                                continue
                            if getattr(sc, "interrupted", False):
                                if out_buf.strip():
                                    asyncio.create_task(_push_english_bubble("transcript", out_buf.strip()))
                                    out_buf = ""
                                await websocket.send_text(json.dumps({"type": "interrupted"}))
                            mt = getattr(sc, "model_turn", None)
                            if mt and getattr(mt, "parts", None):
                                for part in mt.parts:
                                    if getattr(part, "inline_data", None) and part.inline_data.data:
                                        await websocket.send_bytes(part.inline_data.data)
                            in_tr = getattr(sc, "input_transcription", None)
                            if in_tr and getattr(in_tr, "text", None):
                                in_buf += in_tr.text
                                if in_buf.isascii():
                                    await websocket.send_text(json.dumps({"type": "user_transcript", "text": in_buf}))
                            out_tr = getattr(sc, "output_transcription", None)
                            if out_tr and getattr(out_tr, "text", None):
                                if in_buf.strip():
                                    asyncio.create_task(_push_english_bubble("user_transcript", in_buf.strip()))
                                    in_buf = ""
                                out_buf += out_tr.text
                                if out_buf.isascii():
                                    await websocket.send_text(json.dumps({"type": "transcript", "text": out_buf}))
                            if getattr(sc, "turn_complete", False):
                                if in_buf.strip():
                                    asyncio.create_task(_push_english_bubble("user_transcript", in_buf.strip()))
                                    in_buf = ""
                                if out_buf.strip():
                                    asyncio.create_task(_push_english_bubble("transcript", out_buf.strip()))
                                    out_buf = ""
                                await websocket.send_text(json.dumps({"type": "turn_complete"}))
                except Exception as exc:
                    try:
                        await websocket.send_text(json.dumps({"type": "error", "message": str(exc)[:300]}))
                    except Exception:
                        pass

            recv_task = asyncio.create_task(upstream_to_client())
            try:
                while True:
                    msg = await websocket.receive()
                    if "bytes" in msg and msg["bytes"]:
                        await session.send_realtime_input(
                            audio=types.Blob(data=msg["bytes"], mime_type="audio/pcm;rate=16000")
                        )
                    elif "text" in msg and msg["text"]:
                        data = json.loads(msg["text"])
                        if data.get("type") == "stop":
                            break
                        if data.get("type") == "text" and data.get("message"):
                            save_chat_message(user["id"], active_sheet_id, "user", "voice", lang, data["message"])
                            await session.send_client_content(
                                turns=types.Content(role="user", parts=[types.Part.from_text(text=data["message"])]),
                                turn_complete=True,
                            )
            except WebSocketDisconnect:
                pass
            finally:
                recv_task.cancel()
    except Exception as exc:
        err_str = str(exc)
        if "403" in err_str:
            err_msg = (
                "Gemini 4 Live WebSocket rejected (HTTP 403). Your current GEMINI_API_KEY in .env does not have "
                "Live API (BidiGenerateContent) WebSocket permission. Replace GEMINI_API_KEY with a Live-enabled Google AI Studio key (AIza...)."
            )
        else:
            err_msg = f"Gemini 4 Live error: {err_str}"
        try:
            await websocket.send_text(json.dumps({"type": "error", "message": err_msg}))
            await websocket.close()
        except Exception:
            pass
