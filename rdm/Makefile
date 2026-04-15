# =============================================================================
# RDM — Development Commands
# =============================================================================

.PHONY: help dev test lint seed migrate shell logs clean format check

# Default target
help: ## Show this help message
	@echo "RDM — Relational Data Mapper"
	@echo ""
	@echo "Usage: make <target>"
	@echo ""
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

# ── Development ──────────────────────────────────────────────────────────

dev: ## Start all services (backend + postgres + redis + celery + flower)
	docker compose up -d
	@echo ""
	@echo "Services started:"
	@echo "  Backend:  http://localhost:8000"
	@echo "  Docs:     http://localhost:8000/docs"
	@echo "  Flower:   http://localhost:5555"
	@echo "  Postgres: localhost:5432"
	@echo "  Redis:    localhost:6379"

dev-backend: ## Start backend only (assumes postgres + redis are running)
	cd backend && uvicorn src.main:app --host 0.0.0.0 --port 8000 --reload

dev-worker: ## Start Celery worker
	cd backend && celery -A src.tasks.celery_app worker --loglevel=info --concurrency=2

stop: ## Stop all services
	docker compose down

restart: ## Restart all services
	docker compose down && docker compose up -d

# ── Database ─────────────────────────────────────────────────────────────

migrate: ## Run database migrations
	cd backend && alembic upgrade head

migrate-create: ## Create a new migration (usage: make migrate-create msg="add users table")
	cd backend && alembic revision --autogenerate -m "$(msg)"

migrate-rollback: ## Rollback last migration
	cd backend && alembic downgrade -1

migrate-history: ## Show migration history
	cd backend && alembic history --verbose

seed: ## Seed database with development data
	cd backend && python -m seeds.seed

# ── Testing ──────────────────────────────────────────────────────────────

test: ## Run all tests
	cd backend && python -m pytest tests/ -v --tb=short

test-cov: ## Run tests with coverage report
	cd backend && python -m pytest tests/ -v --cov=src --cov-report=html --cov-report=term

test-unit: ## Run unit tests only
	cd backend && python -m pytest tests/ -v -m unit

test-integration: ## Run integration tests only
	cd backend && python -m pytest tests/ -v -m integration

# ── Code Quality ─────────────────────────────────────────────────────────

lint: ## Run linter (ruff)
	cd backend && ruff check src/ tests/

format: ## Format code (ruff)
	cd backend && ruff format src/ tests/

check: ## Run type checker (mypy)
	cd backend && mypy src/ --strict

quality: lint check ## Run all quality checks (lint + type check)

# ── Utilities ────────────────────────────────────────────────────────────

shell: ## Open Python shell with app context
	cd backend && python -c "import asyncio; from src.main import app; print('App loaded. Use asyncio.run() for async calls.')"

logs: ## Tail backend logs
	docker compose logs -f backend

logs-worker: ## Tail Celery worker logs
	docker compose logs -f celery-worker

logs-all: ## Tail all service logs
	docker compose logs -f

clean: ## Remove all containers, volumes, and caches
	docker compose down -v --remove-orphans
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .pytest_cache -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .mypy_cache -exec rm -rf {} + 2>/dev/null || true
	find . -name "*.pyc" -delete 2>/dev/null || true
	rm -rf backend/htmlcov backend/.coverage

# ── Production ───────────────────────────────────────────────────────────

prod-build: ## Build production images
	docker compose -f docker-compose.yml -f docker-compose.prod.yml build

prod-up: ## Start production stack
	docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d

prod-down: ## Stop production stack
	docker compose -f docker-compose.yml -f docker-compose.prod.yml down
