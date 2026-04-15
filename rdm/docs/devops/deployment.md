# Deployment Guide

## Docker Compose (Development / Small Teams)

```bash
docker-compose up -d
```

Services:
- `frontend` — Nginx serving React SPA (port 3000)
- `backend` — Uvicorn + FastAPI (port 8000)
- `worker` — Celery worker for async jobs
- `beat` — Celery beat for scheduled tasks
- `redis` — Redis 7 for cache and task broker
- `postgres` — PostgreSQL 16 for metadata

### Environment Variables

```env
# Backend
DATABASE_URL=postgresql+asyncpg://rdm:rdm@postgres:5432/rdm
REDIS_URL=redis://redis:6379/0
SECRET_KEY=change-me-in-production
OPENAI_API_KEY=sk-...
CORS_ORIGINS=http://localhost:3000

# Frontend
VITE_API_URL=http://localhost:8000
VITE_WS_URL=ws://localhost:8000
```

## Kubernetes (Production)

### Prerequisites
- Kubernetes 1.28+
- Helm 3.14+
- Ingress controller (nginx or traefik)
- cert-manager for TLS

### Deploy with Helm

```bash
# Add Helm repo (private)
helm repo add rdm https://charts.your-org.com/rdm

# Install
helm install rdm rdm/rdm \
  --namespace rdm \
  --create-namespace \
  --values values.production.yaml
```

### Kubernetes Resources

```
infra/k8s/
  namespace.yaml
  backend-deployment.yaml
  backend-service.yaml
  frontend-deployment.yaml
  frontend-service.yaml
  worker-deployment.yaml
  beat-deployment.yaml
  ingress.yaml
  hpa.yaml                  # Horizontal Pod Autoscaler
  pdb.yaml                  # Pod Disruption Budget
  configmap.yaml
  secrets.yaml              # Sealed secrets
```

### Scaling

| Component | Min Replicas | Max Replicas | Scale Trigger |
|---|---|---|---|
| Backend API | 2 | 10 | CPU > 70% or RPS > 500 |
| Celery Workers | 2 | 20 | Queue depth > 100 |
| Frontend | 2 | 5 | CPU > 80% |

### Resource Limits

| Component | CPU Request | CPU Limit | Memory Request | Memory Limit |
|---|---|---|---|---|
| Backend | 250m | 1000m | 256Mi | 1Gi |
| Worker | 500m | 2000m | 512Mi | 2Gi |
| Frontend | 100m | 500m | 128Mi | 512Mi |

## Database Migrations

```bash
# Run migrations
poetry run alembic upgrade head

# In Kubernetes, run as an init container or Job:
kubectl apply -f infra/k8s/migration-job.yaml
```

## Health Checks

| Endpoint | Purpose |
|---|---|
| `GET /api/health` | Liveness probe |
| `GET /api/health/ready` | Readiness probe (checks DB + Redis) |

## Rollback

```bash
# Docker Compose
docker-compose down
docker-compose -f docker-compose.yml up -d --build

# Kubernetes
helm rollback rdm <revision>
```
