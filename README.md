# NextGen ATLAS AI
**Automated Talent Acquisition and Lead Advancement System**

A complete, self-contained, local-first web application for autonomous B2B business development. Runs entirely on your laptop at `http://localhost:8000` with zero external cloud dependencies or monthly hosting fees.

---

## 🎯 Mission

NextGen ATLAS AI is the first AI digital employee of **NextGen HealthTech Academy** (Zimbabwe). It autonomously discovers, investigates, qualifies, and advances B2B opportunities that generate service contracts, partnerships, and international growth—supporting the 12-month goal of scaling from **Seat #1 (founder)** to **10 salaried remote staff**.

---

## ✨ Features

### 🏗️ Architecture (Local-First)
- **Single-port deployment**: FastAPI serves both API and Mission Control UI on `http://localhost:8000`
- **Zero CORS issues**: No separate frontend server needed
- **SQLite database**: Local file at `./data/atlas.db` with full SQLAlchemy ORM
- **Virtual environment**: Automatic setup via launcher scripts

### 🤖 AI & Research
- **Google Gemini 2.5 Flash**: Structured reasoning via official `google-genai` SDK
- **Tavily Search**: Live web search and page extraction via `tavily-python`
- **Offline Safe Test Mode**: Full workflow testing without API keys using realistic sample data

### 🧠 Epistemic Rigor (Zero Hallucinations)
Every intelligence item is classified into **exactly one** of five epistemic categories:
| Category | Description |
|----------|-------------|
| `verified_fact` | Directly observable, citable fact with source URL |
| `evidence_based_interpretation` | Reasoned inference grounded in verified facts |
| `potential_opportunity` | Plausible but unconfirmed commercial fit |
| `unconfirmed_assumption` | Speculative claim (flagged, never acted upon) |
| `recommendation` | Actionable next step for the founder |

**Enforced constraints:**
- Every claim requires: source URL + raw excerpt + UTC timestamp
- Hiring ≠ Outsourcing fit (evaluated separately)
- Human-in-the-loop approval gate (zero outbound without approval)
- Licensing boundaries respected (no clinical practice claims)

### 🎯 Three Mission Tracks
1. **Medical & Healthcare AI** (Principal): Medical AI labs, telehealth, hospitals, healthcare staffing, medtech
2. **Broad AI & Data Annotation**: Foundation models, multimodal labeling, RLHF, AI evaluation/red-teaming
3. **Cross-Industry Staffing & Tech**: SMEs, SaaS, e-commerce, finance needing remote ops or custom tech

### 📊 Mission Control UI (NextGen Brand Palette)
- **Deep Navy** (`#0A192F`) sidebar/header
- **Royal Blue** (`#1D4ED8`) primary actions
- **Sky Blue** (`#38BDF8`) highlights/accents
- **Crisp White** (`#FFFFFF`) cards on **Soft Slate** (`#F8FAFC`) canvas

**Six tabs for 15-minute daily review:**
1. **Command Center** — Launch missions, live progress, KPI cards, seat tracker
2. **Evidence Explorer** — Searchable org list with epistemic evidence drawers
3. **Opportunity Pipeline** — Drag-and-drop Kanban board (9 stages)
4. **Approval Queue** — Split-view: evidence (left) vs editable outreach (right)
5. **Follow-Ups** — Due follow-ups with pre-drafted messages
6. **Reports & Audit** — Executive metrics + full immutable audit log

---

## 🚀 Quick Start

### Prerequisites
- **Python 3.11+** ([Download](https://www.python.org/downloads/))
- **Git** (for cloning)

### One-Command Launch

**Linux/macOS:**
```bash
git clone <your-repo-url>
cd nextgen-atlas-ai
chmod +x start_atlas.sh
./start_atlas.sh
```

**Windows:**
```cmd
git clone <your-repo-url>
cd nextgen-atlas-ai
start_atlas.bat
```

The launcher will:
1. ✅ Create Python virtual environment (`.venv/`)
2. ✅ Install dependencies from `requirements.txt`
3. ✅ Initialize SQLite database (`./data/atlas.db`)
4. ✅ Create `.env` from template (if missing)
5. ✅ Start FastAPI server on `http://localhost:8000`
6. ✅ Open browser automatically (Windows) / prompt to open (Mac/Linux)

### Configure API Keys (for Live Research)
Edit `.env` file:
```env
GEMINI_API_KEY=your_actual_key_from_aistudio.google.com
TAVILY_API_KEY=your_actual_key_from_tavily.com
LIVE_RESEARCH_MODE=true
```

**Without keys**: App runs in **Offline Safe Test Mode** with realistic sample data—perfect for immediate testing!

---

## 📁 Project Structure

```
nextgen-atlas-ai/
├── main.py                 # FastAPI application entry point
├── database.py             # SQLAlchemy models & database setup
├── models.py               # Pydantic request/response models
├── requirements.txt        # Python dependencies
├── .env.example            # Environment template
├── .env                    # Your local config (gitignored)
├── start_atlas.sh          # Linux/macOS launcher
├── start_atlas.bat         # Windows launcher
├── README.md               # This file
├── prompts/
│   └── identity.py         # ATLAS system constitution (loaded on every AI call)
├── services/
│   ├── agent_engine.py     # 10-step autonomous workflow engine
│   └── search_tool.py      # Tavily + Gemini integration
├── static/
│   └── index.html          # Mission Control UI (Tailwind + Alpine.js)
└── data/
    └── atlas.db            # SQLite database (auto-created)
```

---

## 🔄 10-Step Autonomous Workflow

When you launch a mission, ATLAS executes:

| Step | Action | Output |
|------|--------|--------|
| 1 | Parse mission objective, track, geographies | Structured mission plan |
| 2 | Generate targeted queries → Tavily search | Raw organization candidates |
| 3 | Filter directories/spam → inspect real websites | Verified organization pages |
| 4 | Extract claims → classify 5 epistemic categories | Evidence items with sources |
| 5 | Outsourcing fit analysis (not just hiring) | Fit reasoning + division match |
| 6 | Lead score (Evidence 30%, Value 30%, Access 20%, Feasibility 20%) | 0-100 transparent score |
| 7 | Find public decision-makers / corporate contacts | Verified contact channels |
| 8 | Draft personalized email + LinkedIn + compliance footer | Approval-ready drafts |
| 9 | Queue drafts with `pending_approval` status | Human-in-the-loop gate |
| 10 | Write immutable audit log (findings vs leads) | Accountability record |

---

## 🗄️ Database Schema

Core tables with `workspace_id` for future multi-workspace expansion:

- **workspaces** — Tenant configuration
- **missions** — Research missions with progress tracking
- **organizations** — Discovered entities with scores, stages, division match
- **evidence_items** — Epistemically classified claims (5 tiers) with sources
- **contacts** — Public decision-makers & corporate channels
- **opportunities** — Matched offerings, seat estimates, value, next steps
- **outreach_drafts** — Email/LinkedIn drafts with approval workflow
- **follow_ups** — Scheduled follow-ups with strategies
- **audit_logs** — Immutable record of every agent/founder action
- **settings** — API keys, SMTP, research mode, seat tracker

---

## ⌨️ Keyboard Shortcuts (Mission Control)

| Key | Action |
|-----|--------|
| `1-6` | Switch tabs (Command, Evidence, Pipeline, Approvals, Follow-ups, Reports) |
| `Cmd/Ctrl + K` | Focus search in Evidence Explorer |
| `Esc` | Close drawer/modal |
| `Enter` | Submit forms |

---

## 🔒 Security & Compliance

- **Local-first**: No data leaves your machine unless you send outreach
- **API keys**: Stored in local `.env` (gitignored) + database, never in code
- **Outreach compliance**: Every draft includes CAN-SPAM/UK PECR/Australian Spam Act footer
- **Contact collection**: Only publicly listed business emails/profiles
- **Audit trail**: Immutable log of every action for accountability

---

## 🛠️ Development

### Run in Development Mode
```bash
# With auto-reload (already enabled in launchers)
cd nextgen-atlas-ai
source .venv/bin/activate  # Windows: .venv\Scripts\activate
python -m uvicorn main:app --reload --port 8000
```

### Database Migrations
```bash
# Generate migration
alembic revision --autogenerate -m "description"

# Apply migrations
alembic upgrade head
```

### Run Tests
```bash
pytest tests/ -v
```

---

## 📝 License

Proprietary — NextGen HealthTech Academy (Zimbabwe). All rights reserved.

---

## 🤝 Support

For issues or feature requests, contact the NextGen HealthTech Academy team.

**Built with**: FastAPI, SQLAlchemy, Google GenAI, Tavily, Tailwind CSS, Alpine.js