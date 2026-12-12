"""Advanced PDF and Excel report generation for student report cards & class analytics."""

import io
import json
from typing import Any
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.shapes import Drawing, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def generate_class_excel_report(sheet_meta: dict[str, Any], summary: dict[str, Any], attendance_corr: dict[str, Any]) -> bytes:
    """Generate a multi-sheet Excel workbook with KPIs, Student Marks, Subject Analytics & Attendance."""
    wb = Workbook()
    header_fill = PatternFill("solid", fgColor="1E3A8A")
    header_font = Font(color="FFFFFF", bold=True)

    # Sheet 1: Summary KPIs
    ws_sum = wb.active
    ws_sum.title = "Class Summary"
    kpis = summary.get("kpis", {})
    ws_sum.append(["SmartMarks AI — Class Performance Report"])
    ws_sum["A1"].font = Font(size=14, bold=True, color="1E3A8A")
    ws_sum.append(["Exam", sheet_meta.get("exam_name", ""), "Semester", sheet_meta.get("semester", "")])
    ws_sum.append([])
    ws_sum.append(["Metric", "Value"])
    for cell in ws_sum[4]:
        cell.fill = header_fill
        cell.font = header_font
    for label, val in [
        ("Total Students", kpis.get("total_students")),
        ("Class Average (%)", kpis.get("class_average")),
        ("Overall Pass Rate (%)", kpis.get("overall_pass_rate")),
        ("Pass Mark Threshold", kpis.get("pass_mark")),
        ("Weakest Subject", f"{kpis.get('weakest_subject')} ({kpis.get('weakest_subject_avg')}%)"),
        ("Highest Student Average (%)", kpis.get("highest_average")),
        ("Lowest Student Average (%)", kpis.get("lowest_average")),
        ("Attendance-Marks Correlation (r)", attendance_corr.get("correlation", "N/A")),
    ]:
        ws_sum.append([label, val])

    # Sheet 2: Student Marks & Rankings
    ws_stu = wb.create_sheet("Student Marks")
    students = summary.get("students", [])
    subjects = [s["subject"] for s in summary.get("subjects", [])]
    headers = ["Rank", "Student Code", "Student Name", *subjects, "Total", "Average (%)", "Grade", "Percentile", "Status"]
    ws_stu.append(headers)
    for cell in ws_stu[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    for stu in sorted(students, key=lambda x: x["rank"]):
        row = [
            stu["rank"],
            stu["student_code"],
            stu["student_name"],
            *[stu["scores"].get(s, 0) for s in subjects],
            stu["total"],
            stu["average"],
            stu["grade"],
            stu["percentile"],
            "Pass" if stu["passed"] else "Needs Support",
        ]
        ws_stu.append(row)

    # Sheet 3: Subject Analytics
    ws_subj = wb.create_sheet("Subject Analytics")
    ws_subj.append(["Subject", "Mean (%)", "Median (%)", "Min", "Max", "Pass Count", "Fail Count", "Pass Rate (%)", "Gap vs Class"])
    for cell in ws_subj[1]:
        cell.fill = header_fill
        cell.font = header_font
    for s in summary.get("subjects", []):
        ws_subj.append([s["subject"], s["mean"], s["median"], s["min"], s["max"], s["pass_count"], s["fail_count"], s["pass_rate"], s["gap_vs_class"]])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def generate_class_pdf_report(sheet_meta: dict[str, Any], summary: dict[str, Any]) -> bytes:
    """Generate a PDF Class Performance Report with KPIs, subject bar chart, and subject gaps table."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, rightMargin=36, leftMargin=36, topMargin=36, bottomMargin=36)
    styles = getSampleStyleSheet()
    elements = []

    kpis = summary.get("kpis", {})
    elements.append(Paragraph(f"<b>SmartMarks AI — Class Performance Report</b>", styles["Title"]))
    elements.append(Paragraph(f"Exam: {sheet_meta.get('exam_name', '')} | Semester: {sheet_meta.get('semester', '')} | Pass Mark: {kpis.get('pass_mark')}", styles["Normal"]))
    elements.append(Spacer(1, 12))

    # KPI Summary Table
    kpi_table = Table(
        [
            ["Total Students", "Class Average", "Pass Rate", "Weakest Subject"],
            [
                str(kpis.get("total_students", 0)),
                f"{kpis.get('class_average', 0)}%",
                f"{kpis.get('overall_pass_rate', 0)}%",
                f"{kpis.get('weakest_subject', 'N/A')} ({kpis.get('weakest_subject_avg', 0)}%)",
            ],
        ],
        colWidths=[125, 125, 125, 145],
    )
    kpi_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor("#F8FAFC")),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    elements.append(kpi_table)
    elements.append(Spacer(1, 16))

    # Subject Average Bar Chart
    subjects = summary.get("subjects", [])
    if subjects:
        drawing = Drawing(480, 180)
        drawing.add(String(10, 165, "Subject-Wise Average Scores (%)", fontSize=11, fillColor=colors.HexColor("#0F172A")))
        bc = VerticalBarChart()
        bc.x = 40
        bc.y = 30
        bc.height = 120
        bc.width = 410
        bc.data = [[float(s["mean"]) for s in subjects]]
        bc.valueAxis.valueMin = 0
        bc.valueAxis.valueMax = 100
        bc.categoryAxis.categoryNames = [s["subject"][:10] for s in subjects]
        bc.bars[0].fillColor = colors.HexColor("#2563EB")
        drawing.add(bc)
        elements.append(drawing)
        elements.append(Spacer(1, 14))

    # Subject Breakdown Table
    subj_rows = [["Subject", "Mean (%)", "Pass Rate (%)", "Pass / Fail", "Gap vs Class"]]
    for s in subjects:
        subj_rows.append([s["subject"], f"{s['mean']}%", f"{s['pass_rate']}%", f"{s['pass_count']} / {s['fail_count']}", f"{s['gap_vs_class']:+}%"])
    subj_table = Table(subj_rows, colWidths=[140, 85, 95, 95, 105])
    subj_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("ALIGN", (1, 0), (-1, -1), "CENTER"),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    elements.append(subj_table)
    elements.append(Spacer(1, 14))
    elements.append(
        Paragraph(
            f"<i>Automated Insight:</i> The largest subject gap is in <b>{kpis.get('weakest_subject')}</b> "
            f"with an average of <b>{kpis.get('weakest_subject_avg')}%</b>. Targeted revision is recommended.",
            styles["Normal"],
        )
    )

    doc.build(elements)
    return buf.getvalue()


def generate_student_pdf_report(sheet_meta: dict[str, Any], student: dict[str, Any], attendance_pct: float | None = None) -> bytes:
    """Generate an individual Student Report Card PDF."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, rightMargin=40, leftMargin=40, topMargin=40, bottomMargin=40)
    styles = getSampleStyleSheet()
    elements = []

    elements.append(Paragraph("<b>SmartMarks AI — Student Report Card</b>", styles["Title"]))
    elements.append(
        Paragraph(
            f"<b>Student:</b> {student['student_name']} ({student['student_code']}) &nbsp;|&nbsp; "
            f"<b>Exam:</b> {sheet_meta.get('exam_name', '')} ({sheet_meta.get('semester', '')})",
            styles["Normal"],
        )
    )
    elements.append(Spacer(1, 12))

    att_str = f"{attendance_pct}%" if attendance_pct is not None else "N/A"
    meta_table = Table(
        [
            ["Overall Average", "Grade", "Class Rank", "Percentile", "Attendance", "Status"],
            [
                f"{student['average']}%",
                student["grade"],
                f"#{student['rank']}",
                f"{student['percentile']}%",
                att_str,
                "PASS" if student["passed"] else "NEEDS SUPPORT",
            ],
        ],
        colWidths=[85, 65, 75, 80, 85, 110],
    )
    meta_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    elements.append(meta_table)
    elements.append(Spacer(1, 16))

    score_rows = [["Subject", "Score (out of 100)", "Status"]]
    pass_mark = int(sheet_meta.get("pass_mark", 40))
    for subj, sc in student["scores"].items():
        score_rows.append([subj, str(sc), "Pass" if sc >= pass_mark else "Below Pass Mark"])

    score_table = Table(score_rows, colWidths=[220, 140, 140])
    score_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("ALIGN", (1, 0), (-1, -1), "CENTER"),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    elements.append(score_table)
    elements.append(Spacer(1, 14))

    weak = ", ".join(student["weak_subjects"]) if student["weak_subjects"] else "None — all subjects above pass mark"
    elements.append(Paragraph(f"<b>Focus Areas:</b> {weak}", styles["Normal"]))

    doc.build(elements)
    return buf.getvalue()
