<div align="center">

# SmartMarks AI

**Upload class grade sheets, visualize score distributions & subject gaps, manage classrooms & attendance, and talk to your academic data in any language.**

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688?style=flat-square&logo=fastapi&logoColor=white)
![Gemini AI](https://img.shields.io/badge/Gemini-4%20Hydrogen%20%26%20Live-4285F4?style=flat-square&logo=google&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-Database-003B57?style=flat-square&logo=sqlite&logoColor=white)

</div>

---

## What Can You Do with SmartMarks AI?

SmartMarks AI turns raw `.csv` or `.xlsx` mark sheets into an interactive, role-based academic workspace:

- **Instant Class Insights**: Automatically calculates class averages, pass rates, score distribution charts, subject gaps, and attendance correlations—with 100% accurate math.
- **Separate Portals for Every Role**: Dedicated experiences for **Admins**, **Teachers**, **Students**, and **Parents**, each with strict data privacy.
- **Multilingual AI Chat & Live Voice**: Open the side **Assistant & Live Voice** drawer to ask questions by typing or speaking naturally (auto-detects **Tamil, English, Hindi, Spanish, French**, and more).
- **One-Click Reports**: Export formatted **PDF Report Cards**, **Class PDF Reports**, and **Multi-Sheet Excel Workbooks**.

---

## Portals at a Glance

| Role | Login Page | What You Can Do |
| :--- | :--- | :--- |
| **Admin** | `/login` | Control role permissions, edit all users, link Parents to Students, manage Classrooms, inspect user chat logs, and view audit logs. |
| **Teacher** | `/login` | Create multiple Classrooms (`001`, `002`), upload CSV/Excel marks & attendance, add/edit/delete Students, edit marks/passwords/subjects, and export PDF/Excel. |
| **Student** | `/student-login` | Sign in with **Student Code** (e.g., `STU001`) or Email to view **only your own** Total Marks, Percentage, Attendance %, Subject scores, and PDF Report Card. |
| **Parent** | `/login` | View **only your linked children's** exam progress, subject scores, attendance %, and low-performance/attendance alerts. |

---

## Quick Start (5 Minutes)

### 1. Clone & Install Dependencies
```bash
git clone <your-github-repo-url>
cd "SmartMarks AI"
pip install -r requirements.txt
```

### 2. Configure Your `.env` File
Copy the template file and add your Gemini API key:
```bash
cp .env.example .env
```
Open `.env` and fill in your key:
```env
GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_TEXT_MODEL=gemini-4-hydrogen
GEMINI_LIVE_MODEL=gemini-4-live
JWT_SECRET=change_this_to_a_random_secret
DEFAULT_PASS_MARK=40
ADMIN_EMAIL=admin@smartmarks.ai
ADMIN_PASSWORD=Admin@123
```

### 3. Start the Application
```bash
uvicorn backend.main:app --reload
```
Now open your browser:
- **Main Login (Admin / Teacher / Parent)**: `http://127.0.0.1:8000/login`
- **Dedicated Student Login**: `http://127.0.0.1:8000/student-login`

> **Default Admin Login:** `admin@smartmarks.ai` &nbsp;|&nbsp; **Password:** `Admin@123`

---

## How to Use (Step-by-Step)

### For Teachers
1. **Create a Classroom**: Click **`+ Class`** in the top bar to add a Classroom Code (e.g., `001`), Degree (`B.E.`, `B.Tech`, `B.Sc`), Department, Class Name, and Semester (`Semester 1–8`).
2. **Upload Marks (or Try Sample Data)**:
   - Open the **Upload & Students** tab, select the Exam Type (`Midterm`, `Half-Yearly`, `Quarterly`, `Model`, `End-Semester`), Semester, and Pass Mark, then drop your `.csv` or `.xlsx` file.
   - Or click **`Load Sample Data`** in the header for an instant 12-student demo.
   - Students in the uploaded file are automatically registered so they can log in right away (default password: `Student@123`).
3. **Edit Marks, Attendance & Logins**:
   - Open **Subject Heatmap** and click **`Edit`** next to any student to update their Name, Student Code, Email, Password, Attended/Total Days, and Subject Marks—or use **`+ Add Subject`** / **`Rename Subject`**.
4. **Ask the AI Assistant**:
   - Click **`Assistant & Live Voice`** in the top right to ask about class averages, weakest subjects, at-risk students, or how to use platform features.

### For Students
1. Go to `http://127.0.0.1:8000/student-login`.
2. Sign in with your **Student Code** (e.g., `STU001`) or **Email** and Password.
3. View your **Total Marks**, **Overall Percentage**, **Attendance %**, **Subject-Wise Scores**, and download your **Report Card PDF**.

---

## Project Structure

```text
SmartMarks AI/
├── .env.example                # Environment template (copy to .env)
├── .gitignore                  # Protects .env and smartmarks.db from Git commits
├── requirements.txt            # Python packages
├── backend/
│   ├── main.py                 # FastAPI server, page routes & REST endpoints
│   ├── database.py             # SQLite tables & automatic migrations
│   ├── auth.py                 # JWT authentication & role-based access control
│   ├── admin.py                # Admin permissions, users, classrooms & chat audit
│   ├── analyzer.py             # Pandas/NumPy marks, heatmap & attendance analytics
│   ├── rag.py                  # Smart chunking & Gemini embedding retrieval
│   ├── reports.py              # PDF & Excel report generation
│   ├── planner.py              # Study planner, practice questions & what-if tools
│   ├── chatbot.py              # Grounded multilingual AI chat with domain guardrails
│   └── live_voice.py           # Real-time Gemini 4 Live WebSocket voice bridge
├── frontend/
│   ├── login.html              # Staff / Admin / Parent / Student login
│   ├── student-login.html      # Dedicated Student login portal
│   ├── teacher-dashboard.html  # Teacher analytics & classroom workspace
│   ├── student-dashboard.html  # Student personal marks dashboard
│   ├── parent-dashboard.html   # Parent linked-children portal
│   ├── admin.html              # Admin control center
│   └── styles.css & *.js       # 3D glassmorphic UI, Chart.js & Web Audio streaming
├── sample_data/                # Ready-to-test sample CSV files
└── tests/
    └── test_smartmarks.py      # Automated end-to-end test suite
```

---

## Running Automated Tests

```bash
python -m pytest -v
```

---

## Troubleshooting

- **Live Voice microphone not responding?** Make sure you open the site on `http://127.0.0.1:8000` or `http://localhost:8000` in Chrome/Edge and grant microphone permission.
- **Gemini Live connection error?** Confirm your `GEMINI_API_KEY` in `.env` has Gemini Live API access enabled.
- **Changes not visible in browser?** Press `Ctrl + Shift + R` (or `F5`) to reload updated assets.
