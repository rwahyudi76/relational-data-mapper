# Relational Data Mapper (RDM)

**Intelligent ETL platform for visual database-to-database mapping with AI assistance.**

RDM lets you visually map columns between any two databases, apply transformations, and execute data migrations with real-time monitoring. It supports PostgreSQL, MySQL, SQLite, MongoDB, and file sources (CSV, JSON, XML).

## Key Features

- **Visual Mapping Canvas** — Drag-and-drop column mapping with React Flow
- **AI-Powered Suggestions** — Automatic column matching and transformation recommendations
- **20+ Built-in Transforms** — String, numeric, date, masking, validation, and custom expressions
- **Real-time Execution** — WebSocket-based progress streaming with row-level error tracking
- **Deduplication** — 5 strategies: skip, update, upsert, keep-newest, keep-oldest
- **Schema Introspection** — Auto-discover tables, columns, foreign keys, and indexes
- **Data Quality** — Anomaly detection, null spike alerts, distribution monitoring
- **Version Control** — Git-like commit/branch/diff for mapping configurations
- **Pipeline DAGs** — Chain multiple ETL operations into complex workflows
- **Collaborative Editing** — CRDT-based real-time multi-user mapping
- **Reverse ETL** — Export database queries to Google Sheets
- **CLI** — Full command-line interface for automation and CI/CD integration

## Architecture

```
Frontend (React 18 + TypeScript + React Flow)
    |
    v
Backend (FastAPI + SQLAlchemy + Celery)
    |
    +-- PostgreSQL (metadata, mappings, jobs)
    +-- Redis (cache, job queue, WebSocket pub/sub)
    +-- Celery Workers (async job execution)
```

## Quick Start

```bash
# Clone and start with Docker
git clone https://github.com/your-org/rdm.git
cd rdm
docker-compose up -d

# Access the application
open http://localhost:3000
```

See [Getting Started Guide](user-guide/getting-started.md) for detailed setup instructions.

## Documentation

| Section | Description |
|---|---|
| [Getting Started](user-guide/getting-started.md) | 5-minute quick start guide |
| [Mapping Guide](user-guide/mapping-guide.md) | How to create and configure mappings |
| [Transformations](user-guide/transformations.md) | Complete transformation reference |
| [Architecture](developer/architecture.md) | System architecture and design |
| [API Reference](developer/api-reference.md) | REST API endpoint documentation |
| [Contributing](developer/contributing.md) | How to contribute to RDM |
| [Deployment](devops/deployment.md) | Docker and Kubernetes deployment |
| [Monitoring](devops/monitoring.md) | Observability and alerting setup |
| [Security](security/security-whitepaper.md) | Security architecture and practices |
| [Troubleshooting](troubleshooting/common-issues.md) | Common issues and solutions |

## Tech Stack

| Layer | Technology |
|---|---|
| Frontend | React 18, TypeScript, React Flow, TailwindCSS, Zustand |
| Backend | FastAPI, SQLAlchemy 2.0, Pydantic v2, structlog |
| Database | PostgreSQL 16, Redis 7 |
| Task Queue | Celery 5.4, Redis broker |
| AI | OpenAI GPT-4, LangChain |
| Testing | pytest, Jest, Playwright, Locust |
| Infrastructure | Docker, Kubernetes, Terraform |
| CI/CD | GitLab CI |

## License

MIT License. See [LICENSE](../LICENSE) for details.
