# Getting Started

Get RDM running in under 5 minutes.

## Prerequisites

- Docker and Docker Compose (v2.20+)
- Node.js 18+ (for local frontend development)
- Python 3.12+ (for local backend development)

## Option 1: Docker (Recommended)

```bash
# Clone the repository
git clone https://github.com/your-org/rdm.git
cd rdm

# Start all services
docker-compose up -d

# Verify services are running
docker-compose ps
```

Services will be available at:
- **Frontend**: http://localhost:3000
- **Backend API**: http://localhost:8000
- **API Docs (Swagger)**: http://localhost:8000/docs
- **Redis**: localhost:6379
- **PostgreSQL**: localhost:5432

## Option 2: Local Development

### Backend

```bash
cd backend

# Install dependencies
poetry install

# Set up environment
cp .env.example .env
# Edit .env with your database credentials

# Run database migrations
poetry run alembic upgrade head

# Seed demo data (optional)
poetry run python -m seeds.demo

# Start the server
poetry run uvicorn src.main:app --reload --port 8000
```

### Frontend

```bash
cd frontend

# Install dependencies
npm install

# Start development server
npm run dev
```

### Redis & PostgreSQL

```bash
# Start infrastructure only
docker-compose up -d redis postgres
```

## Your First Mapping

### Step 1: Create a Connection

1. Click **Connections** in the sidebar
2. Click **+ New Connection**
3. Select your database type (PostgreSQL, MySQL, etc.)
4. Enter connection details
5. Click **Test Connection** to verify
6. Click **Save**

### Step 2: Upload Source Data

1. Click **Import** in the sidebar
2. Drag a CSV file onto the upload zone (or click to browse)
3. RDM auto-detects columns, types, and data quality

### Step 3: Create a Mapping

1. Click **New Mapping**
2. Select your source (uploaded file or connection)
3. Select your target connection and table
4. Drag columns from source to target to create mappings
5. Or click **Auto Map** for AI-suggested mappings

### Step 4: Add Transformations (Optional)

1. Click on a mapping edge (the line between columns)
2. Click **Add Transform**
3. Choose from 20+ built-in transforms (uppercase, trim, parse date, etc.)
4. Configure parameters
5. Preview the result

### Step 5: Execute

1. Click **Execute** (or **Dry Run** to preview first)
2. Watch real-time progress in the execution panel
3. Review results: rows processed, errors, duration

## Next Steps

- [Mapping Guide](mapping-guide.md) — Advanced mapping techniques
- [Transformations](transformations.md) — Full transformation reference
- [API Reference](../developer/api-reference.md) — Automate with the REST API
