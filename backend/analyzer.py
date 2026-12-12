"""Deterministic Pandas analytics engine for marks, heatmaps, leaderboards, attendance & trend estimates."""

import io
import json
from typing import Any
import numpy as np
import pandas as pd
from backend.database import DEFAULT_GRADING_CONFIG, get_db


SCORE_BUCKETS = [
    ("0-20", 0, 20),
    ("21-40", 21, 40),
    ("41-60", 41, 60),
    ("61-80", 61, 80),
    ("81-100", 81, 100),
]


def assign_letter_grade(percentage: float, scale: list[dict[str, Any]] | None = None) -> str:
    """Map a percentage score to a letter grade using the configured scale."""
    active_scale = scale or DEFAULT_GRADING_CONFIG["scale"]
    ordered = sorted(active_scale, key=lambda x: float(x["min"]), reverse=True)
    for item in ordered:
        if percentage >= float(item["min"]):
            return str(item["grade"])
    return "F"


def parse_grade_file(file_bytes: bytes, filename: str) -> tuple[pd.DataFrame, str, str, list[str]]:
    """Parse CSV or XLSX grade sheet and detect student code, name, and subject columns."""
    lower = filename.lower()
    if lower.endswith(".csv"):
        df = pd.read_csv(io.BytesIO(file_bytes))
    elif lower.endswith((".xlsx", ".xls")):
        df = pd.read_excel(io.BytesIO(file_bytes))
    else:
        raise ValueError("Unsupported file format. Please upload a .csv or .xlsx file.")

    df = df.dropna(how="all").copy()
    if df.empty:
        raise ValueError("Uploaded grade sheet is empty.")

    df.columns = [str(c).strip() for c in df.columns]

    code_col = None
    name_col = None
    for col in df.columns:
        cl = col.lower()
        if code_col is None and any(k in cl for k in ["roll", "code", "id", "reg"]):
            code_col = col
        elif name_col is None and any(k in cl for k in ["name", "student"]):
            name_col = col

    if name_col is None:
        non_num = [c for c in df.columns if not pd.api.types.is_numeric_dtype(df[c])]
        name_col = non_num[0] if non_num else df.columns[0]

    if code_col is None:
        df["__student_code"] = [f"STU{idx + 1:03d}" for idx in range(len(df))]
        code_col = "__student_code"

    exclude = {code_col, name_col, "exam", "exam_name", "semester", "class", "department"}
    subject_cols: list[str] = []
    for col in df.columns:
        if col in exclude or col.lower() in exclude:
            continue
        numeric_series = pd.to_numeric(df[col], errors="coerce")
        if numeric_series.notna().sum() > 0:
            df[col] = numeric_series.fillna(0.0).clip(lower=0.0, upper=100.0)
            subject_cols.append(col)

    if not subject_cols:
        raise ValueError("No numeric subject score columns detected in the uploaded file.")

    df[code_col] = df[code_col].astype(str).str.strip()
    df[name_col] = df[name_col].astype(str).str.strip()
    return df, code_col, name_col, subject_cols


def analyze_grade_dataframe(
    df: pd.DataFrame,
    code_col: str,
    name_col: str,
    subject_cols: list[str],
    pass_mark: int = 40,
    grading_scale: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute exact KPIs, distributions, subject gaps, heatmap, and leaderboard."""
    total_students = len(df)
    scores_matrix = df[subject_cols].to_numpy(dtype=float)

    student_averages = scores_matrix.mean(axis=1)
    student_totals = scores_matrix.sum(axis=1)
    max_possible = float(len(subject_cols) * 100)
    passed_all_mask = (scores_matrix >= pass_mark).all(axis=1)
    overall_pass_rate = round(float(passed_all_mask.mean() * 100), 2)
    class_average = round(float(student_averages.mean()), 2)

    # Score distribution buckets (based on student average %)
    distribution = []
    for label, low, high in SCORE_BUCKETS:
        if low == 0:
            count = int(((student_averages >= low) & (student_averages <= high)).sum())
        else:
            count = int(((student_averages >= low) & (student_averages <= high)).sum())
        distribution.append({"bucket": label, "count": count})

    # Per-subject stats & gaps
    subjects_summary = []
    subject_toppers = []
    for subj in subject_cols:
        col_vals = df[subj].astype(float)
        mean_val = round(float(col_vals.mean()), 2)
        median_val = round(float(col_vals.median()), 2)
        min_val = round(float(col_vals.min()), 2)
        max_val = round(float(col_vals.max()), 2)
        pass_cnt = int((col_vals >= pass_mark).sum())
        fail_cnt = total_students - pass_cnt
        pass_rate = round(float(pass_cnt / total_students * 100), 2)
        gap_vs_class = round(mean_val - class_average, 2)

        subjects_summary.append(
            {
                "subject": subj,
                "mean": mean_val,
                "median": median_val,
                "min": min_val,
                "max": max_val,
                "pass_count": pass_cnt,
                "fail_count": fail_cnt,
                "pass_rate": pass_rate,
                "gap_vs_class": gap_vs_class,
                "high_failure_risk": pass_rate < 60.0,
            }
        )

        top_idx = col_vals.idxmax()
        subject_toppers.append(
            {
                "subject": subj,
                "student_code": str(df.loc[top_idx, code_col]),
                "student_name": str(df.loc[top_idx, name_col]),
                "score": round(float(df.loc[top_idx, subj]), 2),
            }
        )

    # Sort subjects weakest first for Subject Gaps
    subjects_by_gap = sorted(subjects_summary, key=lambda x: x["mean"])
    weakest_subject = subjects_by_gap[0] if subjects_by_gap else None

    # Student records + rankings + percentiles
    order_indices = np.argsort(-student_averages)
    ranks = np.empty_like(order_indices)
    ranks[order_indices] = np.arange(1, total_students + 1)

    students_list = []
    heatmap_rows = []
    for idx in range(total_students):
        avg = round(float(student_averages[idx]), 2)
        tot = round(float(student_totals[idx]), 2)
        rank = int(ranks[idx])
        percentile = round(float(((total_students - rank) / max(total_students - 1, 1)) * 100), 1) if total_students > 1 else 100.0
        subj_scores = {subj: round(float(df.iloc[idx][subj]), 2) for subj in subject_cols}
        weak_subjs = [s for s, sc in subj_scores.items() if sc < pass_mark]
        passed = len(weak_subjs) == 0

        students_list.append(
            {
                "student_code": str(df.iloc[idx][code_col]),
                "student_name": str(df.iloc[idx][name_col]),
                "scores": subj_scores,
                "total": tot,
                "max_total": max_possible,
                "average": avg,
                "grade": assign_letter_grade(avg, grading_scale),
                "passed": passed,
                "weak_subjects": weak_subjs,
                "rank": rank,
                "percentile": percentile,
            }
        )

        heatmap_rows.append(
            {
                "student_code": str(df.iloc[idx][code_col]),
                "student_name": str(df.iloc[idx][name_col]),
                "needs_support": not passed or avg < (pass_mark + 10),
                "cells": [
                    {
                        "subject": subj,
                        "score": subj_scores[subj],
                        "status": "fail" if subj_scores[subj] < pass_mark else ("warn" if subj_scores[subj] < 60 else "pass"),
                    }
                    for subj in subject_cols
                ],
            }
        )

    leaderboard = sorted(students_list, key=lambda s: s["rank"])

    return {
        "kpis": {
            "total_students": total_students,
            "class_average": class_average,
            "overall_pass_rate": overall_pass_rate,
            "pass_mark": pass_mark,
            "weakest_subject": weakest_subject["subject"] if weakest_subject else "N/A",
            "weakest_subject_avg": weakest_subject["mean"] if weakest_subject else 0,
            "highest_average": round(float(student_averages.max()), 2),
            "lowest_average": round(float(student_averages.min()), 2),
        },
        "distribution": distribution,
        "subjects": subjects_by_gap,
        "subject_toppers": subject_toppers,
        "heatmap": heatmap_rows,
        "leaderboard": leaderboard,
        "students": students_list,
    }


def parse_attendance_file(file_bytes: bytes, filename: str) -> list[dict[str, Any]]:
    """Parse CSV or XLSX attendance records."""
    lower = filename.lower()
    if lower.endswith(".csv"):
        df = pd.read_csv(io.BytesIO(file_bytes))
    elif lower.endswith((".xlsx", ".xls")):
        df = pd.read_excel(io.BytesIO(file_bytes))
    else:
        raise ValueError("Unsupported attendance file format. Use .csv or .xlsx.")

    df = df.dropna(how="all").copy()
    if df.empty:
        raise ValueError("Uploaded attendance file is empty.")

    df.columns = [str(c).strip() for c in df.columns]
    col_map = {c.lower(): c for c in df.columns}

    code_col = next((c for k, c in col_map.items() if any(t in k for t in ["code", "roll", "id"])), None)
    name_col = next((c for k, c in col_map.items() if any(t in k for t in ["name", "student"])), None)
    total_col = next((c for k, c in col_map.items() if "total" in k), None)
    attended_col = next((c for k, c in col_map.items() if any(t in k for t in ["attend", "present"])), None)
    pct_col = next((c for k, c in col_map.items() if "percent" in k or "pct" in k or "%" in k), None)

    if not name_col and not code_col:
        raise ValueError("Attendance sheet must contain Student Name or Student Code.")

    records = []
    for idx, row in df.iterrows():
        s_code = str(row[code_col]).strip() if code_col else f"STU{idx + 1:03d}"
        s_name = str(row[name_col]).strip() if name_col else s_code
        if total_col and attended_col:
            total_days = max(int(pd.to_numeric(row[total_col], errors="coerce") or 100), 1)
            attended_days = max(int(pd.to_numeric(row[attended_col], errors="coerce") or 0), 0)
            pct = round(min(attended_days / total_days * 100.0, 100.0), 2)
        elif pct_col:
            pct = round(float(np.clip(pd.to_numeric(row[pct_col], errors="coerce") or 0.0, 0.0, 100.0)), 2)
            total_days = 100
            attended_days = int(round(pct))
        else:
            raise ValueError("Attendance sheet must include Total_Days & Attended_Days, or Percentage.")

        records.append(
            {
                "student_code": s_code,
                "student_name": s_name,
                "total_days": total_days,
                "attended_days": attended_days,
                "percentage": pct,
                "low_attendance": pct < 75.0,
            }
        )
    return records


def compute_attendance_correlation(sheet_id: str) -> dict[str, Any]:
    """Correlate latest attendance records with student averages in the given grade sheet."""
    with get_db() as conn:
        sheet = conn.execute("SELECT summary_json, class_id FROM grade_sheets WHERE id = ?", (sheet_id,)).fetchone()
        if not sheet:
            return {"correlation": None, "points": [], "low_attendance_count": 0}
        summary = json.loads(sheet["summary_json"])
        att_rows = conn.execute(
            """
            SELECT student_code, student_name, total_days, attended_days, percentage
            FROM attendance
            WHERE class_id IS ? OR ? IS NULL
            ORDER BY recorded_at DESC
            """,
            (sheet["class_id"], sheet["class_id"]),
        ).fetchall()

    att_by_code = {}
    for r in att_rows:
        code = r["student_code"].upper()
        if code not in att_by_code:
            att_by_code[code] = dict(r)

    points = []
    att_vals = []
    mark_vals = []
    low_alerts = []
    for stu in summary.get("students", []):
        code = stu["student_code"].upper()
        att = att_by_code.get(code)
        if att:
            points.append(
                {
                    "student_code": stu["student_code"],
                    "student_name": stu["student_name"],
                    "attendance_pct": att["percentage"],
                    "average_marks": stu["average"],
                }
            )
            att_vals.append(att["percentage"])
            mark_vals.append(stu["average"])
            if att["percentage"] < 75.0:
                low_alerts.append(
                    {
                        "student_code": stu["student_code"],
                        "student_name": stu["student_name"],
                        "attendance_pct": att["percentage"],
                        "average_marks": stu["average"],
                    }
                )

    corr = None
    if len(att_vals) >= 2 and np.std(att_vals) > 0 and np.std(mark_vals) > 0:
        corr = round(float(np.corrcoef(att_vals, mark_vals)[0, 1]), 3)

    return {
        "correlation": corr,
        "points": points,
        "low_attendance_alerts": low_alerts,
        "low_attendance_count": len(low_alerts),
    }


def compute_student_progress_and_prediction(student_code: str, pass_mark: int = 40) -> dict[str, Any]:
    """Compute historical exam progression, subject-wise improvement %, and linear-trend estimate."""
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT m.exam_name, m.semester, m.subject, m.score, gs.created_at, gs.id AS sheet_id
            FROM marks m
            JOIN grade_sheets gs ON m.sheet_id = gs.id
            WHERE UPPER(m.student_code) = UPPER(?)
            ORDER BY gs.created_at ASC, m.id ASC
            """,
            (student_code,),
        ).fetchall()

    if not rows:
        return {
            "student_code": student_code,
            "exams": [],
            "subject_improvements": [],
            "prediction": {
                "is_estimate": True,
                "disclaimer": "Statistical estimate based on historical trends; not a guaranteed result.",
                "predicted_next_average": None,
                "trend": "insufficient_data",
                "at_risk": False,
            },
        }

    exam_groups: dict[str, dict[str, Any]] = {}
    for r in rows:
        key = f"{r['sheet_id']}"
        if key not in exam_groups:
            exam_groups[key] = {
                "sheet_id": r["sheet_id"],
                "exam_name": r["exam_name"],
                "semester": r["semester"],
                "subjects": {},
            }
        exam_groups[key]["subjects"][r["subject"]] = float(r["score"])

    exams = []
    for ex in exam_groups.values():
        vals = list(ex["subjects"].values())
        ex["average"] = round(sum(vals) / max(len(vals), 1), 2)
        exams.append(ex)

    # Subject-wise improvement between earliest and latest exam
    subject_improvements = []
    if len(exams) >= 2:
        first_subjs = exams[0]["subjects"]
        last_subjs = exams[-1]["subjects"]
        for subj, latest_score in last_subjs.items():
            prev_score = first_subjs.get(subj)
            if prev_score is not None:
                diff = round(latest_score - prev_score, 2)
                pct_change = round((diff / prev_score * 100.0), 1) if prev_score > 0 else 0.0
                subject_improvements.append(
                    {
                        "subject": subj,
                        "previous_score": prev_score,
                        "current_score": latest_score,
                        "change": diff,
                        "improvement_pct": pct_change,
                    }
                )

    avgs = [e["average"] for e in exams]
    if len(avgs) >= 2:
        x = np.arange(len(avgs), dtype=float)
        slope = float(np.polyfit(x, avgs, 1)[0])
        predicted = round(float(np.clip(avgs[-1] + slope, 0.0, 100.0)), 2)
        trend = "improving" if slope > 1.0 else ("declining" if slope < -1.0 else "stable")
    else:
        slope = 0.0
        predicted = avgs[-1]
        trend = "stable"

    at_risk = predicted < (pass_mark + 5) or trend == "declining"
    return {
        "student_code": student_code,
        "exams": exams,
        "subject_improvements": subject_improvements,
        "prediction": {
            "is_estimate": True,
            "disclaimer": "Statistical estimate based on historical trends; not a guaranteed result.",
            "predicted_next_average": predicted,
            "slope_per_exam": round(slope, 2),
            "trend": trend,
            "at_risk": at_risk,
        },
    }


def compute_class_predictions(sheet_id: str) -> dict[str, Any]:
    """Generate performance trend estimates for all students in a sheet."""
    with get_db() as conn:
        sheet = conn.execute("SELECT summary_json, pass_mark FROM grade_sheets WHERE id = ?", (sheet_id,)).fetchone()
        if not sheet:
            return {"is_estimate": True, "disclaimer": "Statistical estimate; not a guaranteed result.", "students": []}
        summary = json.loads(sheet["summary_json"])
        pass_mark = int(sheet["pass_mark"])

    results = []
    for stu in summary.get("students", []):
        prog = compute_student_progress_and_prediction(stu["student_code"], pass_mark=pass_mark)
        pred = prog["prediction"]
        results.append(
            {
                "student_code": stu["student_code"],
                "student_name": stu["student_name"],
                "current_average": stu["average"],
                "predicted_next_average": pred["predicted_next_average"],
                "trend": pred["trend"],
                "at_risk": pred["at_risk"],
                "exams_analyzed": len(prog["exams"]),
            }
        )

    return {
        "is_estimate": True,
        "disclaimer": "Statistical estimate based on historical trends; not a guaranteed result.",
        "at_risk_count": sum(1 for r in results if r["at_risk"]),
        "improving_count": sum(1 for r in results if r["trend"] == "improving"),
        "declining_count": sum(1 for r in results if r["trend"] == "declining"),
        "students": results,
    }
