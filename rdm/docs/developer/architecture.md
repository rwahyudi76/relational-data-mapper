# Architecture Overview

## System Architecture

```mermaid
graph TB
    subgraph Frontend
        UI[React 18 SPA]
        RF[React Flow Canvas]
        WS_FE[WebSocket Client]
    end

    subgraph API Layer
        FW[FastAPI]
        MW[Middleware Stack]
        WS_BE[WebSocket Server]
    end

    subgraph Services
        EE[Execution Engine]
        IE[Introspector]
        TF[Transform Pipeline]
        AI[AI Assistant]
        DD[Dedup Engine]
        AN[Anomaly Detector]
    end

    subgraph Task Queue
        CW[Celery Workers]
        RB[Redis Broker]
    end

    subgraph Data Stores
        PG[(PostgreSQL)]
        RD[(Redis Cache)]
    end

    subgraph External
        SRC[(Source DBs)]
        TGT[(Target DBs)]
        GS[Google Sheets]
        OAI[OpenAI API]
    end

    UI --> FW
    RF --> FW
    WS_FE --> WS_BE
    FW --> MW --> Services
    EE --> CW
    CW --> RB
    Services --> PG
    Services --> RD
    EE --> SRC
    EE --> TGT
    AI --> OAI
```

## Component Layers

### Frontend (React 18 + TypeScript)

| Component | Purpose |
|---|---|
| MappingCanvas | Visual column mapping with React Flow |
| DataPreview | Preview source/target data with quality indicators |
| FlowAnimation | Animated particles during execution |
| TimeTravel | Timeline replay of job execution |
| SchemaDiff | Visual schema comparison |
| DataProfiler | Column statistics and quality scores |
| LineageGraph | Data lineage visualization |
| AIChatSidebar | AI assistant chat panel |

State management: Zustand for global state, React Query for API caching.

### Backend (FastAPI + SQLAlchemy)

| Module | Path | Purpose |
|---|---|---|
| Routes | `src/routes/` | API endpoint definitions |
| Services | `src/services/` | Business logic layer |
| Models | `src/models/` | SQLAlchemy ORM models |
| Tasks | `src/tasks/` | Celery async task definitions |
| Middleware | `src/middleware/` | Auth, CORS, rate limiting, logging |
| WebSocket | `src/ws/` | Real-time communication |
| Cache | `src/cache/` | Redis caching layer |
| Errors | `src/errors/` | Custom exception hierarchy |

### Database Schema

```mermaid
erDiagram
    users ||--o{ workspaces : owns
    workspaces ||--o{ connections : contains
    workspaces ||--o{ mappings : contains
    connections ||--o{ mappings : "source/target"
    mappings ||--o{ transformation_rules : has
    mappings ||--o{ jobs : executes
    jobs ||--o{ job_rows : tracks
    jobs ||--o{ job_errors : logs
    jobs ||--o{ lineage_records : records
    mappings ||--o{ version_commits : versioned
```

### Key Design Decisions

See ADR documents for rationale:
- [ADR-001: FastAPI](../adr/001-fastapi.md) — Why FastAPI over Flask/Django
- [ADR-002: React Flow](../adr/002-react-flow.md) — Why React Flow for mapping
- [ADR-003: Celery + Redis](../adr/003-celery-redis.md) — Why Celery for async processing

## Data Flow: ETL Execution

```mermaid
sequenceDiagram
    participant UI as Frontend
    participant API as FastAPI
    participant Q as Celery Queue
    participant W as Worker
    participant S as Source DB
    participant T as Target DB
    participant WS as WebSocket

    UI->>API: POST /api/jobs (mapping_id)
    API->>Q: Enqueue job
    API-->>UI: 202 Accepted (job_id)
    UI->>WS: Subscribe to job events

    Q->>W: Dequeue job
    W->>S: Read batch (LIMIT 500)
    W->>W: Apply transforms
    W->>W: Resolve FK references
    W->>W: Detect anomalies
    W->>T: INSERT batch
    W->>WS: Broadcast progress
    WS-->>UI: Progress update

    Note over W: Repeat for each batch

    W->>API: Update job status = COMPLETED
    W->>WS: Broadcast completion
    WS-->>UI: Job complete
```

## Error Handling Strategy

All errors use structured error codes (`RDM-XXXX`):

| Range | Category |
|---|---|
| RDM-1000 | Authentication & Authorization |
| RDM-2000 | Connection & Introspection |
| RDM-3000 | Mapping & Transformation |
| RDM-4000 | Execution & Jobs |
| RDM-5000 | File Parsing |
| RDM-6000 | AI Services |
| RDM-9000 | WOW Features (collab, scheduling, etc.) |

## Performance Targets

| Metric | Target |
|---|---|
| API response (p95) | < 200ms |
| ETL throughput | 1000+ rows/sec |
| WebSocket latency | < 50ms |
| File upload (10MB) | < 5s |
| Schema introspection | < 3s |
| AI suggestion | < 5s |
