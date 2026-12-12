# SmartMarks AI — Academic Analytics & Live Voice Platform

**SmartMarks AI** is a multi-role academic analytics and student marks intelligence web application built with **Python (FastAPI)**, **SQLite**, **Pandas**, **Chart.js**, **Three.js**, **RAG**, and **Gemini AI (`gemini-4-hydrogen` + `gemini-4-live`)**.

It empowers **Administrators**, **Teachers**, **Students**, and **Parents** with deterministic grade analytics, attendance tracking, downloadable PDF/Excel reports, strict role-based privacy, and a collapsible multilingual Side AI Assistant with real-time **Gemini 4 Live** voice interaction.

---

## Key Features

### Multi-Role Portals & Strict RBAC
- **Admin Control Center (`/admin`)**:
  - Live **Role Permission Matrix** for `teacher`, `student`, and `parent` roles.
  - Full User CRUD (create/edit Name, Email, Password, Role, Student Code, Active status).
  - **Parent–Student Linking** (parents can strictly view only Admin-linked children).
  - **Classroom & Department Management** (Classroom Code, Degree, Department, Semester) with Classroom Inspector and Audit Logs.
  - **Separate User Chat & Voice History Viewer** for auditing conversations per user.
- **Teacher Analytics Workspace (`/teacher-dashboard`)**:
  - **Multi-Classroom Selector & Creation**: Manage separate classrooms (e.g., `001 • CSE - Section A • B.E. (Semester 1)`), each with isolated students, sheets, attendance, and analytics.
  - **CSV / Excel Grade Sheet Upload**: Supports Exam Types (`Midterm`, `Half-Yearly`, `Quarterly`, `Model`, `End-Semester`) and Semesters (`1–8`); auto-registers students from uploaded files.
  - **Inline Marks, Attendance & Subject Management**: Edit student marks, attendance days/percentage, and login credentials directly from the **Smart Subject Heatmap**, plus add or rename subjects across a class sheet.
  - **Student-Only Account Management**: Teachers can add, edit, bulk-import (with duplicate detection), and delete Student accounts only.
  - **Analytics & Reports**: Score Distribution histograms, Subject Gaps, Attendance–Marks correlation ($r$), Class Leaderboard, Trend Predictions (*badged as statistical estimates*), and one-click **PDF** & **Excel** reports.
- **Dedicated Student Portal (`/student-login` & `/student-dashboard`)**:
  - Sign in using **Student Code** (e.g., `STU001`) or Email.
  - Privacy-isolated view displaying only the logged-in student's **Total Marks**, **Overall Percentage**, **Attendance %**, **Grade**, **Subject-Wise Scores**, and **PDF Report Card**.
- **Parent Portal (`/parent-dashboard`)**:
  - Strictly isolated to Admin-linked children (`403 Forbidden` otherwise), displaying exam progress charts, subject scores, attendance percentage, and low-performance/attendance alerts.

### RAG Pipeline & Gemini 4 Live Voice Assistant
- **Clean Data Chunking & RAG (`backend/rag.py`)**: Splits uploaded sheets into Class Overview, Subject Summary, and Individual Student Record chunks indexed via batch Gemini embeddings (`gemini-embedding-2`) with local keyword fallback.
- **Gemini 4 Live Voice (`backend/live_voice.py`, `frontend/voice.js`)**: Real-time bidirectional audio-to-audio streaming (`16kHz` PCM mic resampling + echo cancellation -> `gemini-4-live` -> `24kHz` PCM playback) with **Auto-Detect** spoken language matching and English chat transcript logging.
- **Strict Domain Guardrails (`backend/chatbot.py`)**: Explains SmartMarks AI features and answers marks/attendance questions while refusing unrelated coding or off-topic requests.

### 3D Glassmorphic UI
- Responsive Light & Dark themes with translucent glass cards, multi-color KPI contrast, cursor-tracked 3D card tilt, Three.js login sculpture, ambient 3D dashboard geometry, and a morphing 3D voice orb.

---

## Project Structure

```text
SmartMarks AI/
├── .env.example                # Environment variable template
├── .gitignore                  # Excludes .env, *.db, caches, and temp files
├── requirements.txt            # Python dependencies
├── SmartMarks_AI_Presentation_v2.pptx
├── backend/
│   ├── __init__.py
│   ├── main.py                 # FastAPI app, HTML routes, REST APIs & WS /ws/live
│   ├── database.py             # SQLite schema, safe migrations & default Admin seed
│   ├── models.py               # Pydantic request/response schemas
│   ├── auth.py                 # PBKDF2 password hashing, JWT & RBAC guards
│   ├── admin.py                # Admin APIs: users, links, permissions, classes, audit, chats
│   ├── analyzer.py             # Deterministic Pandas/NumPy stats, heatmap & predictions
│   ├── rag.py                  # Sheet chunking & batch Gemini embeddings retrieval
│   ├── reports.py              # ReportLab PDF & OpenPyXL Excel report generators
│   ├── planner.py              # Study planner, practice questions & what-if calculator
│   ├── chatbot.py              # Grounded multilingual chat + domain guardrails + fallback
│   └── live_voice.py           # Gemini 4 Live bidirectional WebSocket audio bridge
├── frontend/
│   ├── login.html              # Staff / Admin / Parent / Student login & signup
│   ├── student-login.html      # Dedicated Student login page (Code or Email)
│   ├── teacher-dashboard.html  # Teacher workspace + Side AI Drawer
│   ├── student-dashboard.html  # Student-only marks portal + Side AI Drawer
│   ├── parent-dashboard.html   # Parent portal + Side AI Drawer
│   ├── admin.html              # Admin Control Center + Side AI Drawer
│   ├── styles.css              # Glassmorphic Light/Dark 3D design system
│   ├── ui3d.js                 # Three.js 3D visuals, card tilt & acoustic voice orb
│   ├── auth.js                 # Shared API client, route guards, theme & password toggles
│   ├── assistant.js            # Collapsible Side AI Drawer & markdown formatting
│   ├── voice.js                # 16kHz PCM mic capture & 24kHz Gemini Live playback
│   ├── teacher.js              # Classrooms, CSV/XLSX upload, heatmap & edit modals
│   ├── student.js              # Focused student marks, attendance & PDF report card
│   ├── parent.js               # Linked children selector, alerts & progress charts
│   └── admin.js                # Permission matrix, users, classrooms, audit & chat viewer
├── sample_data/
│   ├── sample_grades.csv       # Sample multi-subject class grade sheet
│   └── sample_attendance.csv   # Sample attendance records
└── tests/
    └── test_smartmarks.py      # End-to-end pytest verification suite
```

---

## Setup & Installation

### 1. Install Dependencies
```bash
pip install -r requirements.txt
```

### 2. Configure Environment Variables
Copy `.env.example` to `.env` and add your Gemini API key:
```bash
cp .env.example .env
```
Update `.env`:
```env
GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_TEXT_MODEL=gemini-4-hydrogen
GEMINI_LIVE_MODEL=gemini-4-live
JWT_SECRET=change_this_to_a_random_secret
DEFAULT_PASS_MARK=40
ADMIN_EMAIL=admin@smartmarks.ai
ADMIN_PASSWORD=Admin@123
```

### 3. Run the Server
```bash
uvicorn backend.main:app --reload
```
Open in your browser:
- **Main Login**: `http://127.0.0.1:8000/login`
- **Dedicated Student Login**: `http://127.0.0.1:8000/student-login`
- **Default Admin Credentials**: `admin@smartmarks.ai` / `Admin@123`

---

## Running Tests
```bash
python -m pytest -v
```
