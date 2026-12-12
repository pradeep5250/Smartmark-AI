"""RAG Pipeline: clean grade-sheet chunking, fast batch embedding, and retrieval."""

import json
import math
import os
import re
from typing import Any
from backend.database import get_db


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _cosine_sim(v1: list[float], v2: list[float]) -> float:
    if not v1 or not v2 or len(v1) != len(v2):
        return 0.0
    dot = sum(a * b for a, b in zip(v1, v2))
    n1 = math.sqrt(sum(a * a for a in v1))
    n2 = math.sqrt(sum(b * b for b in v2))
    return dot / (n1 * n2) if n1 > 0 and n2 > 0 else 0.0


def _embed_batch_gemini(texts: list[str]) -> list[list[float]] | None:
    """Batch-embed multiple texts in a single fast Gemini API call."""
    api_key = os.getenv("GEMINI_API_KEY", "")
    if not api_key or api_key.startswith("your_") or not texts:
        return None
    try:
        from google import genai
        client = genai.Client(api_key=api_key)
        res = client.models.embed_content(model="gemini-embedding-2", contents=texts)
        if res and getattr(res, "embeddings", None) and len(res.embeddings) == len(texts):
            return [list(e.values) for e in res.embeddings]
    except Exception:
        return None
    return None


def _embed_text_gemini(text: str) -> list[float] | None:
    batch = _embed_batch_gemini([text])
    return batch[0] if batch else None


def index_sheet_for_rag(sheet_id: str, exam_name: str, semester: str, summary: dict[str, Any]) -> int:
    """Split grade sheet summary into clean Class, Subject, and Student chunks and store in SQLite."""
    chunks: list[tuple[str, dict[str, Any], str]] = []
    kpis = summary.get("kpis", {})

    # 1. Class Overview Chunk
    overview_text = (
        f"Class Overview for {exam_name} ({semester}): "
        f"Total Students: {kpis.get('total_students')}, "
        f"Class Average: {kpis.get('class_average')}%, "
        f"Overall Pass Rate: {kpis.get('overall_pass_rate')}%, "
        f"Pass Mark Threshold: {kpis.get('pass_mark')}, "
        f"Weakest Subject: {kpis.get('weakest_subject')} ({kpis.get('weakest_subject_avg')}%), "
        f"Highest Average: {kpis.get('highest_average')}%, "
        f"Lowest Average: {kpis.get('lowest_average')}%."
    )
    chunks.append(("overview", {"exam": exam_name, "semester": semester}, overview_text))

    # 2. Subject Summary Chunks
    for subj in summary.get("subjects", []):
        subj_text = (
            f"Subject Summary - {subj['subject']} ({exam_name}, {semester}): "
            f"Mean: {subj['mean']}%, Median: {subj['median']}%, Min: {subj['min']}, Max: {subj['max']}, "
            f"Pass Count: {subj['pass_count']}, Fail Count: {subj['fail_count']}, "
            f"Pass Rate: {subj['pass_rate']}%, Gap vs Class Average: {subj['gap_vs_class']:+}%."
        )
        chunks.append(("subject", {"subject": subj["subject"]}, subj_text))

    # 3. Individual Student Record Chunks
    for stu in summary.get("students", []):
        scores_str = ", ".join(f"{k}: {v}" for k, v in stu["scores"].items())
        weak_str = ", ".join(stu["weak_subjects"]) if stu["weak_subjects"] else "None"
        stu_text = (
            f"Student Record - {stu['student_name']} (Code: {stu['student_code']}, Rank #{stu['rank']}, "
            f"Percentile: {stu['percentile']}%): Scores [{scores_str}], "
            f"Total: {stu['total']}/{stu['max_total']}, Average: {stu['average']}%, Grade: {stu['grade']}, "
            f"Status: {'Passed' if stu['passed'] else 'Needs Support / Failed'}, Weak Subjects: {weak_str}."
        )
        chunks.append(
            ("student", {"student_code": stu["student_code"], "student_name": stu["student_name"]}, stu_text)
        )

    embeddings = _embed_batch_gemini([c[2] for c in chunks]) if len(chunks) <= 80 else None

    with get_db() as conn:
        conn.execute("DELETE FROM rag_chunks WHERE sheet_id = ?", (sheet_id,))
        for idx, (c_type, meta, content) in enumerate(chunks):
            emb = embeddings[idx] if embeddings else None
            conn.execute(
                """
                INSERT INTO rag_chunks (sheet_id, chunk_type, metadata_json, content, embedding_json)
                VALUES (?, ?, ?, ?, ?)
                """,
                (sheet_id, c_type, json.dumps(meta), content, json.dumps(emb) if emb else None),
            )
    return len(chunks)


def retrieve_rag_context(sheet_id: str, query: str, top_k: int = 12, use_embeddings: bool = True) -> list[str]:
    """Retrieve top-K relevant chunks for a user query using embeddings + keyword overlap."""
    with get_db() as conn:
        rows = conn.execute(
            "SELECT chunk_type, content, embedding_json FROM rag_chunks WHERE sheet_id = ?",
            (sheet_id,),
        ).fetchall()

    if not rows:
        return []

    query_tokens = set(_tokenize(query))
    has_embeddings = any(r["embedding_json"] for r in rows)
    query_emb = _embed_text_gemini(query) if (use_embeddings and has_embeddings) else None

    scored: list[tuple[float, str]] = []
    for r in rows:
        content = r["content"]
        c_tokens = set(_tokenize(content))
        overlap = len(query_tokens & c_tokens) / max(len(query_tokens), 1)
        bonus = 0.25 if r["chunk_type"] in ("overview", "subject") else 0.0
        vec_score = 0.0
        if query_emb and r["embedding_json"]:
            vec_score = _cosine_sim(query_emb, json.loads(r["embedding_json"]))
        total_score = (0.65 * vec_score + 0.35 * overlap + bonus) if vec_score > 0 else (overlap + bonus)
        scored.append((total_score, content))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [item[1] for item in scored[:top_k]]
