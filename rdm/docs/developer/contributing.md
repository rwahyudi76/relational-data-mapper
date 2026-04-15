# Contributing to RDM

## Development Setup

```bash
# Fork and clone
git clone https://github.com/YOUR_USERNAME/rdm.git
cd rdm

# Install backend dependencies
cd backend && poetry install && cd ..

# Install frontend dependencies
cd frontend && npm install && cd ..

# Start infrastructure
docker-compose up -d redis postgres

# Run backend
cd backend && poetry run uvicorn src.main:app --reload --port 8000

# Run frontend (in separate terminal)
cd frontend && npm run dev
```

## Branch Naming

```
feature/MMDD-short-description
fix/MMDD-short-description
chore/MMDD-short-description
```

## Commit Messages

Use conventional commits:

```
feat: add column concatenation transform
fix: handle null values in date parsing
test: add dedup engine unit tests
docs: update API reference for jobs endpoint
chore: upgrade SQLAlchemy to 2.0.31
```

## Code Style

### Backend (Python)
- Formatter: `black` (line length 100)
- Linter: `ruff`
- Type checker: `mypy --strict`
- Imports: `isort`
- Docstrings: Google style

### Frontend (TypeScript)
- Formatter: `prettier`
- Linter: `eslint`
- Naming: PascalCase components, camelCase functions

## Testing

```bash
# Backend tests
cd backend
poetry run pytest -v
poetry run pytest -v --cov=src --cov-report=html

# Frontend tests
cd frontend
npm test
npm run test:coverage

# E2E tests
npx playwright test

# Load tests
locust -f tests/load/locustfile.py --host=http://localhost:8000
```

## Pull Request Process

1. Create a feature branch from `develop`
2. Make changes with tests
3. Run `make lint` and `make test`
4. Open PR to `develop`
5. Fill in PR template (summary, test plan, screenshots)
6. Address review feedback
7. Squash merge when approved

## Architecture Rules

- Database layer first, UI layer last
- Every API endpoint must have authorization
- Every service function must have error handling with RDM error codes
- No business logic in route handlers (delegate to services)
- All async I/O must use async/await (no sync blocking)
