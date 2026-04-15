# Security Architecture

## Overview

RDM handles sensitive database credentials and customer data. Security is implemented at every layer: authentication, authorization, data encryption, input validation, and audit logging.

## Authentication

### JWT Token Flow
- Access tokens: 15-minute expiry, RS256 signed
- Refresh tokens: 7-day expiry, stored hashed in DB, single-use
- Token rotation: new refresh token issued on each refresh
- Revocation: token blacklist in Redis with TTL matching expiry

### Two-Factor Authentication (TOTP)
- RFC 6238 TOTP implementation (pyotp)
- QR code provisioning for authenticator apps
- 10 single-use backup codes (bcrypt hashed)
- Enforced for admin users, optional for standard users

### OAuth2 / Social Login
- Google OAuth2 (authorization code flow with PKCE)
- GitHub OAuth2
- SAML 2.0 for enterprise SSO

### Password Policy
- Minimum 12 characters
- Must contain: uppercase, lowercase, digit, special character
- Bcrypt hashing with cost factor 12
- Breached password check (Have I Been Pwned k-anonymity API)
- Account lockout after 5 failed attempts (15-minute window)

## Authorization

### Role-Based Access Control (RBAC)
| Role | Permissions |
|---|---|
| Owner | Full access, manage members, billing |
| Admin | Manage connections, mappings, users |
| Editor | Create/edit mappings, run jobs |
| Viewer | Read-only access to mappings and job results |

### Resource-Level Authorization
- Every API endpoint checks user's workspace membership
- Connection credentials only decrypted at execution time
- Job results scoped to workspace

## Data Protection

### Encryption at Rest
- Database credentials encrypted with AES-256-GCM
- Encryption key stored in environment variable (or AWS KMS in production)
- Uploaded files encrypted on disk

### Encryption in Transit
- TLS 1.3 enforced for all HTTP/WebSocket connections
- Database connections use SSL when available
- Internal service communication over TLS

### Credential Storage
- Connection passwords encrypted before database storage
- Decrypted only in-memory during connection testing and job execution
- Never logged, never included in API responses
- Redis credentials stored as encrypted values with TTL

## Input Validation

### SQL Injection Prevention
- All queries use parameterized statements (SQLAlchemy ORM)
- Column/table names validated against introspected schema
- No raw SQL concatenation anywhere in codebase

### XSS Prevention
- API returns JSON with proper Content-Type headers
- Frontend uses React's automatic escaping
- CSP headers configured to prevent inline scripts

### File Upload Security
- File type validation (CSV, JSON, XML only)
- Max file size: 100MB
- Filename sanitization (no path traversal)
- Files stored with UUID names, not user-provided names
- Virus scanning (ClamAV) before processing

## Audit Logging

Every security-relevant action is logged:
- Authentication events (login, logout, 2FA, password change)
- Authorization failures (403 responses)
- Connection credential access
- Job execution start/complete/fail
- Admin actions (user management, role changes)

Audit logs are:
- Immutable (append-only table)
- Retained for 90 days (configurable)
- Include: timestamp, user_id, action, resource, IP address, user agent

## Rate Limiting

| Endpoint | Limit |
|---|---|
| POST /auth/login | 5 requests/minute per IP |
| POST /auth/register | 3 requests/minute per IP |
| POST /api/* (authenticated) | 100 requests/minute per user |
| POST /files/upload | 10 requests/minute per user |
| WebSocket connections | 5 per user |

## Dependency Security

- `pip-audit` in CI pipeline for Python vulnerability scanning
- `npm audit` in CI pipeline for Node.js
- Dependabot/Renovate for automated dependency updates
- No dependencies with known critical CVEs allowed in production

## Incident Response

See [Incident Response Runbook](../runbooks/incident-response.md).
