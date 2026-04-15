#!/usr/bin/env bash
# =============================================================================
# RDM — Automated PostgreSQL Backup with S3 Upload
# =============================================================================
# Usage:
#   ./scripts/backup.sh                 # Uses default env vars
#   DB_HOST=... DB_NAME=... ./scripts/backup.sh
#
# Required env vars:
#   DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME
#   S3_BUCKET, AWS_REGION (or S3_ENDPOINT for MinIO)
#
# Schedule via cron:
#   0 2 * * * /opt/rdm/scripts/backup.sh >> /var/log/rdm-backup.log 2>&1
# =============================================================================

set -euo pipefail

# ── Configuration ────────────────────────────────────────────────────────────

DB_HOST="${DB_HOST:-localhost}"
DB_PORT="${DB_PORT:-5432}"
DB_USER="${DB_USER:-rdm}"
DB_PASSWORD="${DB_PASSWORD:?DB_PASSWORD is required}"
DB_NAME="${DB_NAME:-rdm}"

S3_BUCKET="${S3_BUCKET:?S3_BUCKET is required}"
S3_PREFIX="${S3_PREFIX:-backups/rdm}"
AWS_REGION="${AWS_REGION:-us-east-1}"

BACKUP_DIR="${BACKUP_DIR:-/tmp/rdm-backups}"
RETENTION_DAYS="${RETENTION_DAYS:-30}"
TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
BACKUP_FILE="${BACKUP_DIR}/${DB_NAME}_${TIMESTAMP}.sql.gz"

# ── Functions ────────────────────────────────────────────────────────────────

log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"
}

cleanup() {
    if [ -f "${BACKUP_FILE}" ]; then
        rm -f "${BACKUP_FILE}"
        log "Cleaned up local backup file"
    fi
}
trap cleanup EXIT

# ── Pre-flight checks ───────────────────────────────────────────────────────

for cmd in pg_dump gzip aws; do
    if ! command -v "$cmd" &>/dev/null; then
        log "ERROR: Required command '$cmd' not found"
        exit 1
    fi
done

mkdir -p "${BACKUP_DIR}"

# ── Backup ───────────────────────────────────────────────────────────────────

log "Starting backup: ${DB_NAME}@${DB_HOST}:${DB_PORT}"

export PGPASSWORD="${DB_PASSWORD}"

pg_dump \
    --host="${DB_HOST}" \
    --port="${DB_PORT}" \
    --username="${DB_USER}" \
    --dbname="${DB_NAME}" \
    --format=plain \
    --no-owner \
    --no-privileges \
    --verbose \
    --clean \
    --if-exists \
    2>/dev/null | gzip -9 > "${BACKUP_FILE}"

unset PGPASSWORD

BACKUP_SIZE=$(stat -f%z "${BACKUP_FILE}" 2>/dev/null || stat --format=%s "${BACKUP_FILE}" 2>/dev/null)
log "Backup complete: ${BACKUP_FILE} ($(( BACKUP_SIZE / 1024 / 1024 )) MB)"

# ── Upload to S3 ─────────────────────────────────────────────────────────────

S3_KEY="${S3_PREFIX}/$(date +%Y/%m)/${DB_NAME}_${TIMESTAMP}.sql.gz"

log "Uploading to s3://${S3_BUCKET}/${S3_KEY}"

aws s3 cp \
    "${BACKUP_FILE}" \
    "s3://${S3_BUCKET}/${S3_KEY}" \
    --region "${AWS_REGION}" \
    --storage-class STANDARD_IA \
    --only-show-errors

log "Upload complete: s3://${S3_BUCKET}/${S3_KEY}"

# ── Verify upload ────────────────────────────────────────────────────────────

S3_SIZE=$(aws s3api head-object \
    --bucket "${S3_BUCKET}" \
    --key "${S3_KEY}" \
    --region "${AWS_REGION}" \
    --query "ContentLength" \
    --output text 2>/dev/null || echo "0")

if [ "${S3_SIZE}" -eq "${BACKUP_SIZE}" ]; then
    log "Verification passed: S3 size matches local (${S3_SIZE} bytes)"
else
    log "WARNING: Size mismatch! Local=${BACKUP_SIZE}, S3=${S3_SIZE}"
fi

# ── Cleanup old S3 backups ───────────────────────────────────────────────────

log "Cleaning up backups older than ${RETENTION_DAYS} days"

CUTOFF_DATE=$(date -d "-${RETENTION_DAYS} days" +%Y-%m-%d 2>/dev/null || \
    date -v-"${RETENTION_DAYS}d" +%Y-%m-%d 2>/dev/null)

aws s3api list-objects-v2 \
    --bucket "${S3_BUCKET}" \
    --prefix "${S3_PREFIX}/" \
    --region "${AWS_REGION}" \
    --query "Contents[?LastModified<='${CUTOFF_DATE}'].Key" \
    --output text 2>/dev/null | tr '\t' '\n' | while IFS= read -r key; do
        if [ -n "${key}" ] && [ "${key}" != "None" ]; then
            log "Deleting old backup: s3://${S3_BUCKET}/${key}"
            aws s3 rm "s3://${S3_BUCKET}/${key}" --region "${AWS_REGION}" --only-show-errors
        fi
    done

log "Backup pipeline complete"
