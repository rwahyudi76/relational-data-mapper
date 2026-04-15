# Incident Response Runbook

## Severity Levels

| Level | Definition | Response Time | Examples |
|---|---|---|---|
| **SEV-1** | Service down, all users affected | 15 min | API unreachable, DB down, data corruption |
| **SEV-2** | Major feature broken, many users affected | 1 hour | Job execution failing, auth broken, data loss risk |
| **SEV-3** | Minor feature broken, workaround exists | 4 hours | UI glitch, slow performance, non-critical error |
| **SEV-4** | Cosmetic or low-impact issue | Next business day | Typo, minor UI inconsistency |

## Incident Workflow

```
1. DETECT    → Alert fires or user reports issue
2. TRIAGE    → Assign severity, identify owner
3. MITIGATE  → Stop the bleeding (rollback, disable feature, scale up)
4. DIAGNOSE  → Find root cause
5. FIX       → Deploy fix
6. VERIFY    → Confirm fix resolves the issue
7. POSTMORTEM → Document learnings (within 48 hours)
```

## SEV-1: Service Down

### API Not Responding

```bash
# 1. Check pod status
kubectl get pods -n rdm

# 2. Check logs
kubectl logs -n rdm deployment/rdm-backend --tail=100

# 3. Check database connectivity
kubectl exec -n rdm deployment/rdm-backend -- python -c "from src.db.session import engine; print('DB OK')"

# 4. Check Redis
kubectl exec -n rdm deployment/rdm-backend -- python -c "import redis; r=redis.from_url('redis://redis:6379'); print(r.ping())"

# 5. Restart if needed
kubectl rollout restart deployment/rdm-backend -n rdm

# 6. If restart fails, rollback
helm rollback rdm <last-known-good-revision>
```

### Database Down

```bash
# 1. Check PostgreSQL status
kubectl get pods -l app=postgres -n rdm

# 2. Check PG logs
kubectl logs -n rdm statefulset/postgres --tail=100

# 3. Check disk space
kubectl exec -n rdm statefulset/postgres -- df -h /var/lib/postgresql/data

# 4. Check connections
kubectl exec -n rdm statefulset/postgres -- psql -U rdm -c "SELECT count(*) FROM pg_stat_activity;"

# 5. If disk full, clean old data
kubectl exec -n rdm statefulset/postgres -- psql -U rdm -c "DELETE FROM job_rows WHERE created_at < NOW() - INTERVAL '7 days';"
kubectl exec -n rdm statefulset/postgres -- psql -U rdm -c "VACUUM FULL job_rows;"
```

## SEV-2: Job Execution Failures

### All Jobs Failing

```bash
# 1. Check Celery workers
kubectl get pods -l app=rdm-worker -n rdm

# 2. Check worker logs for errors
kubectl logs -n rdm deployment/rdm-worker --tail=200

# 3. Check Redis broker
kubectl exec -n rdm deployment/rdm-backend -- python -c "
import redis
r = redis.from_url('redis://redis:6379')
print('Queue length:', r.llen('celery'))
print('Active tasks:', r.hlen('unacked'))
"

# 4. Restart workers
kubectl rollout restart deployment/rdm-worker -n rdm

# 5. Check for stuck tasks
# Cancel all pending jobs older than 1 hour via API
```

### High Error Rate (> 5%)

```bash
# 1. Check error patterns
# GET /api/jobs?status=failed&limit=20 — look for common error types

# 2. Check recent deployments
helm history rdm -n rdm

# 3. If caused by recent deploy, rollback
helm rollback rdm <previous-revision>
```

## SEV-2: Authentication Broken

```bash
# 1. Check SECRET_KEY hasn't changed
kubectl get secret rdm-secrets -n rdm -o jsonpath='{.data.SECRET_KEY}' | base64 -d

# 2. Check Redis for token blacklist
kubectl exec -n rdm deployment/rdm-backend -- python -c "
import redis
r = redis.from_url('redis://redis:6379')
print('Token blacklist size:', r.dbsize())
"

# 3. If Redis wiped, all refresh tokens are invalidated — users must re-login
# This is expected behavior, not a bug
```

## Communication Template

### Internal (Slack/Teams)

```
[SEV-X] RDM — <brief description>

Impact: <who/what is affected>
Status: Investigating / Mitigating / Resolved
Owner: <name>
Started: <time>
Last update: <time>

Next update in: <time>
```

### External (Status Page)

```
[Investigating] We are aware of issues with <feature>.
We are actively investigating and will provide updates.

[Mitigating] We have identified the cause and are deploying a fix.
Some users may experience <degraded behavior> during this time.

[Resolved] The issue has been resolved. All services are operating normally.
Duration: <start> to <end>
```

## Post-Mortem Template

```markdown
# Post-Mortem: <Incident Title>

**Date:** YYYY-MM-DD
**Severity:** SEV-X
**Duration:** X minutes/hours
**Owner:** <name>

## Summary
One-paragraph summary of what happened.

## Timeline
- HH:MM — Alert fired / Issue reported
- HH:MM — Incident triaged, SEV-X declared
- HH:MM — Root cause identified
- HH:MM — Fix deployed
- HH:MM — Verified resolved

## Root Cause
What actually caused the incident.

## Impact
- Users affected: X
- Data loss: Yes/No
- Revenue impact: $X (if applicable)

## What Went Well
- (e.g., alerting caught it quickly)

## What Went Wrong
- (e.g., no runbook existed for this scenario)

## Action Items
| Action | Owner | Due Date |
|---|---|---|
| Add monitoring for X | @engineer | YYYY-MM-DD |
| Add runbook for Y | @sre | YYYY-MM-DD |
| Fix root cause Z | @engineer | YYYY-MM-DD |
```
