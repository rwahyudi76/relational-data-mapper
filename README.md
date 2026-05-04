<div align="center">

**Built by [BaoDev.studio](https://baodev.studio/)** — Senior Engineers + AI Agents

[![LinkedIn](https://img.shields.io/badge/LinkedIn-Rizky%20Wahyudi-0A66C2?logo=linkedin)](https://www.linkedin.com/in/rizky-wahyudi76/)
[![Portfolio](https://img.shields.io/badge/Portfolio-baodev.studio-000?logo=googlechrome&logoColor=white)](https://baodev.studio/)

</div>

---

# Relational Data Mapper (RDM)

**Visual ETL pipeline that maps Google Sheets data to PostgreSQL with drag-and-drop canvas, AI-assisted transformations, and real-time execution.**

Stop writing one-off migration scripts. Map your spreadsheet data visually and let RDM handle the rest.

## What It Does

RDM is a visual data mapping platform that lets you connect Google Sheets (or CSV/Excel), preview the data, drag-and-drop columns onto target database tables, apply transformations, and execute the migration — all from an interactive canvas UI with real-time progress tracking.

## Key Features

- **Drag-and-Drop Mapping Canvas** — ReactFlow-based visual interface for connecting source columns to target tables with transformation nodes.
- **Google Sheets Integration** — OAuth2 connection with live data preview, sheet selection, and change detection.
- **AI-Assisted Schema Mapping** — Claude-powered suggestions for column mapping, type detection, and transformation rules.
- **Real-Time Execution Monitoring** — WebSocket-driven progress bars, row counts, error streams, and ETA calculations.
- **Row-Level Validation** — Constraint checking, duplicate detection, foreign key verification before insert.
- **Generated SQL Preview** — See the exact INSERT/UPSERT statements before execution.
- **Async Processing** — Celery workers handle large datasets without blocking the UI.
- **Conflict Resolution** — Detect and resolve duplicate keys, type mismatches, and constraint violations interactively.
- **Incremental Sync** — Re-run mappings to sync only changed rows.
- **Rollback Support** — Undo migrations with generated DELETE/restore scripts.

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Backend | Python, FastAPI |
| Frontend | Next.js 14, ReactFlow, Tailwind CSS |
| Database | PostgreSQL |
| Cache | Redis |
| Queue | Celery + Redis |
| Real-time | WebSocket (FastAPI) |
| AI | Claude API (schema suggestions) |
| Auth | JWT + OAuth2 (Google) |

## Architecture

```
Google Sheets → OAuth2 → RDM Backend → Mapping Engine
                                      → Transformation Pipeline
                                      → Validation Layer
                                      → PostgreSQL Target
                                      ↕ WebSocket → Frontend Canvas
```

## Getting Started

```bash
# Clone the repository
git clone https://gitlab.com/w11ga/rdm.git
cd rdm

# Start infrastructure
docker compose up -d

# Run the backend
cd rdm/backend && pip install -e . && uvicorn src.main:app --reload

# Run the frontend
cd frontend && pnpm install && pnpm dev
```

## Project Structure

```
rdm/
├── backend/
│   ├── src/
│   │   ├── routes/        # API endpoints
│   │   ├── services/      # Business logic (ETL, transforms, AI)
│   │   ├── models/        # SQLAlchemy models
│   │   └── middleware/    # Auth, rate limiting, CORS
│   └── tests/
└── frontend/
    └── src/               # Next.js app with ReactFlow canvas
```

---

## Bahasa Indonesia

### Tentang Proyek

RDM adalah platform visual untuk memetakan data dari Google Sheets ke PostgreSQL. Dengan antarmuka drag-and-drop, Anda bisa menghubungkan kolom sumber ke tabel target, menerapkan transformasi, dan menjalankan migrasi — semuanya dengan monitoring real-time.

### Fitur Utama

- **Canvas Drag-and-Drop** — Antarmuka visual berbasis ReactFlow untuk mapping kolom.
- **Integrasi Google Sheets** — Koneksi OAuth2 dengan preview data langsung.
- **AI-Assisted Mapping** — Saran otomatis dari Claude untuk mapping dan deteksi tipe data.
- **Monitoring Real-time** — Progress bar, hitungan baris, dan stream error via WebSocket.
- **Validasi Per-Baris** — Pengecekan constraint dan deteksi duplikat sebelum insert.
- **Preview SQL** — Lihat statement INSERT/UPSERT sebelum eksekusi.

### Teknologi

Python, FastAPI, Next.js 14, PostgreSQL, Redis, Celery, ReactFlow, WebSocket
## License

This project is part of the [BaoDev.studio](https://baodev.studio/) portfolio. Source code is available for review and learning purposes.
