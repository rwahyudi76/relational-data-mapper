#!/usr/bin/env bash
# =============================================================================
# RDM — Restore PostgreSQL from S3 Backup
# =============================================================================
# Usage:
#   ./scripts/restore.sh                          # Restore latest backup
#   ./scripts/restore.sh rdm_20260327_020000      # Restore specific backup
#   S3_KEY=backups/rdm/2026/03/rdm_xxx.sql.gz ./scripts/restore.sh
#
# Required env vars:
#   DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME
#   S3_BUCKET, AWS_REGION
#
# WARNING: This will DROP and recreate the target database!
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

RESTORE_DIR="${RESTORE_DIR:-/tmp/rdm-restore}"
BACKUP_NAME="${1:-}"

# ── Functions ────────────────────────────────────────────────────────────────

log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"
}

cleanup() {
    if [ -d "${RESTORE_DIR}" ]; then
        rm -rf "${RESTORE_DIR}"
        log "Cleaned up restore directory"
    fi
}
trap cleanup EXIT

# ── Pre-flight checks ───────────────────────────────────────────────────────

for cmd in psql gunzip aws; do
    if ! command -v "$cmd" &>/dev/null; then
        log "ERROR: Required command '$cmd' not found"
        exit 1
    fi
done

mkdir -p "${RESTORE_DIR}"

# ── Find the backup to restore ──────────────────────────────────────────────

if [ -n "${S3_KEY:-}" ]; then
    # Direct S3 key provided
    RESTORE_KEY="${S3_KEY}"
elif [ -n "${BACKUP_NAME}" ]; then
    # Search for the backup by name
    log "Searching for backup: ${BACKUP_NAME}"
    RESTORE_KEY=$(aws s3api list-objects-v2 \
        --bucket "${S3_BUCKET}" \
        --prefix "${S3_PREFIX}/" \
        --region "${AWS_REGION}" \
        --query "Contents[?contains(Key, '${BACKUP_NAME}')].Key" \
        --output text 2>/dev/null | head -1)

    if [ -z "${RESTORE_KEY}" ] || [ "${RESTORE_KEY}" = "None" ]; then
        log "ERROR: Backup not found: ${BACKUP_NAME}"
        log "Available backups:"
        aws s3 ls "s3://${S3_BUCKET}/${S3_PREFIX}/" --recursive --region "${AWS_REGION}" | tail -10
        exit 1
    fi
else
    # Get the latest backup
    log "Finding latest backup..."
    RESTORE_KEY=$(aws s3api list-objects-v2 \
        --bucket "${S3_BUCKET}" \
        --prefix "${S3_PREFIX}/" \
        --region "${AWS_REGION}" \
        --query "sort_by(Contents, &LastModified)[-1].Key" \
        --output text 2>/dev/null)

    if [ -z "${RESTORE_KEY}" ] || [ "${RESTORE_KEY}" = "None" ]; then
        log "ERROR: No backups found in s3://${S3_BUCKET}/${S3_PREFIX}/"
        exit 1
    fi
fi

log "Will restore from: s3://${S3_BUCKET}/${RESTORE_KEY}"

# ── Confirmation ─────────────────────────────────────────────────────────────

echo ""
echo "================================================================="
echo "  WARNING: This will DROP and recreate database '${DB_NAME}'"
echo "  on ${DB_HOST}:${DB_PORT}"
echo ""
echo "  Backup: ${RESTORE_KEY}"
echo "================================================================="
echo ""

read -rp "Type 'yes' to confirm: " CONFIRM
if [ "${CONFIRM}" != "yes" ]; then
    log "Restore cancelled by user"
    exit 0
fi

# ── Download backup ──────────────────────────────────────────────────────────

RESTORE_FILE="${RESTORE_DIR}/restore.sql.gz"
SQL_FILE="${RESTORE_DIR}/restore.sql"

log "Downloading backup..."
aws s3 cp \
    "s3://${S3_BUCKET}/${RESTORE_KEY}" \
    "${RESTORE_FILE}" \
    --region "${AWS_REGION}" \
    --only-show-errors

log "Decompressing..."
gunzip -c "${RESTORE_FILE}" > "${SQL_FILE}"

SQL_SIZE=$(stat -f%z "${SQL_FILE}" 2>/dev/null || stat --format=%s "${SQL_FILE}" 2>/dev/null)
log "SQL file ready: $(( SQL_SIZE / 1024 / 1024 )) MB"

# ── Terminate existing connections ───────────────────────────────────────────

export PGPASSWORD="${DB_PASSWORD}"

log "Terminating existing connections to ${DB_NAME}..."
psql \
    --host="${DB_HOST}" \
    --port="${DB_PORT}" \
    --username="${DB_USER}" \
    --dbname="postgres" \
    --command="
        SELECT pg_terminate_backend(pid)
        FROM pg_stat_activity
        WHERE datname = '${DB_NAME}'
          AND pid <> pg_backend_pid();
    " 2>/dev/null || true

# ── Restore ──────────────────────────────────────────────────────────────────

log "Restoring database..."

psql \
    --host="${DB_HOST}" \
    --port="${DB_PORT}" \
    --username="${DB_USER}" \
    --dbname="${DB_NAME}" \
    --single-transaction \
    --set ON_ERROR_STOP=off \
    --file="${SQL_FILE}" \
    2>&1 | tail -5

unset PGPASSWORD

# ── Verify ───────────────────────────────────────────────────────────────────

log "Verifying restore..."

export PGPASSWORD="${DB_PASSWORD}"

TABLE_COUNT=$(psql \
    --host="${DB_HOST}" \
    --port="${DB_PORT}" \
    --username="${DB_USER}" \
    --dbname="${DB_NAME}" \
    --tuples-only \
    --command="SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public';" \
    2>/dev/null | tr -d ' ')

unset PGPASSWORD

log "Restore complete: ${TABLE_COUNT} tables in database"
log "Source: s3://${S3_BUCKET}/${RESTORE_KEY}"
