"""SAML 2.0 SSO service — placeholder implementation.

Provides:
    - SAML assertion parsing (XML → user attributes)
    - Just-In-Time (JIT) user creation from IdP attributes
    - SSO login/callback flow structure

Note: Full SAML integration requires python3-saml or pysaml2.
This module provides the service interface and data extraction logic
so the wiring is ready when a SAML library is added.
"""

from __future__ import annotations

import base64
import hashlib
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.errors.base import AuthenticationError, ExternalServiceError, ValidationError
from src.services.auth import create_access_token, create_refresh_token

logger = structlog.get_logger(__name__)

# SAML namespaces used in assertion parsing
SAML_NS = {
    "saml": "urn:oasis:names:tc:SAML:2.0:assertion",
    "samlp": "urn:oasis:names:tc:SAML:2.0:protocol",
}

# Standard SAML attribute names (map IdP attributes to our user fields)
ATTRIBUTE_MAP: dict[str, str] = {
    # Common attribute names from various IdPs
    "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress": "email",
    "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/givenname": "first_name",
    "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/surname": "last_name",
    "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name": "full_name",
    "email": "email",
    "Email": "email",
    "firstName": "first_name",
    "lastName": "last_name",
    "displayName": "full_name",
}


def parse_saml_response(saml_response_b64: str) -> dict[str, Any]:
    """Parse a base64-encoded SAML response and extract user attributes.

    This is a simplified parser for the assertion payload. Production use
    MUST validate the XML signature, timestamps, and audience.

    Returns:
        Dict with extracted user attributes: email, full_name, saml_name_id, etc.
    """
    try:
        xml_bytes = base64.b64decode(saml_response_b64)
        root = ET.fromstring(xml_bytes)
    except Exception as exc:
        raise AuthenticationError(
            message="Invalid SAML response: cannot decode or parse XML",
            code="RDM-1080",
        ) from exc

    # Extract NameID (primary identifier from IdP)
    name_id_elem = root.find(".//saml:NameID", SAML_NS)
    name_id = name_id_elem.text if name_id_elem is not None else None

    # Extract attributes from AttributeStatement
    attributes: dict[str, str] = {}
    for attr_elem in root.findall(".//saml:Attribute", SAML_NS):
        attr_name = attr_elem.get("Name", "")
        value_elem = attr_elem.find("saml:AttributeValue", SAML_NS)
        if value_elem is not None and value_elem.text:
            mapped_name = ATTRIBUTE_MAP.get(attr_name, attr_name)
            attributes[mapped_name] = value_elem.text

    # Extract conditions (timestamps)
    conditions = root.find(".//saml:Conditions", SAML_NS)
    not_before = conditions.get("NotBefore") if conditions is not None else None
    not_on_or_after = conditions.get("NotOnOrAfter") if conditions is not None else None

    # Extract issuer
    issuer_elem = root.find(".//saml:Issuer", SAML_NS)
    issuer = issuer_elem.text if issuer_elem is not None else None

    # Build full_name from first + last if not directly provided
    if "full_name" not in attributes:
        first = attributes.get("first_name", "")
        last = attributes.get("last_name", "")
        if first or last:
            attributes["full_name"] = f"{first} {last}".strip()

    email = attributes.get("email") or name_id
    if not email or "@" not in str(email):
        raise AuthenticationError(
            message="SAML response does not contain a valid email",
            code="RDM-1081",
        )

    return {
        "saml_name_id": name_id,
        "email": email.lower(),
        "full_name": attributes.get("full_name", email.split("@")[0]),
        "first_name": attributes.get("first_name"),
        "last_name": attributes.get("last_name"),
        "issuer": issuer,
        "not_before": not_before,
        "not_on_or_after": not_on_or_after,
        "raw_attributes": attributes,
    }


class SAMLAuthService:
    """Handles SAML SSO login with JIT user provisioning."""

    async def process_saml_response(
        self,
        db: AsyncSession,
        *,
        saml_response_b64: str,
        workspace_id: str | None = None,
    ) -> dict[str, Any]:
        """Process a SAML assertion, create/update user, return JWT tokens.

        Args:
            saml_response_b64: Base64-encoded SAML response from IdP
            workspace_id: Optional workspace to auto-join the user to

        Returns:
            Dict with access_token, refresh_token, user info
        """
        # Parse assertion
        saml_data = parse_saml_response(saml_response_b64)

        # JIT user creation or update
        user_data = await self._jit_provision(
            db,
            email=saml_data["email"],
            full_name=saml_data["full_name"],
            saml_name_id=saml_data.get("saml_name_id"),
            issuer=saml_data.get("issuer"),
        )

        # Auto-join workspace if specified
        if workspace_id and user_data.get("is_new"):
            await self._auto_join_workspace(db, user_id=user_data["id"], workspace_id=workspace_id)

        # Build JWT response
        from src.config import get_settings

        settings = get_settings()
        extra_claims = {
            "email": user_data["email"],
            "full_name": user_data["full_name"],
            "is_superuser": user_data.get("is_superuser", False),
            "auth_method": "saml",
        }
        access_token = create_access_token(user_data["id"], extra_claims=extra_claims)
        refresh_token = create_refresh_token(user_data["id"])

        logger.info(
            "saml_login_success",
            user_id=user_data["id"],
            issuer=saml_data.get("issuer"),
            is_new=user_data.get("is_new", False),
        )

        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer",
            "expires_in": (settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES or 15) * 60,
            "user": {
                "id": user_data["id"],
                "email": user_data["email"],
                "full_name": user_data["full_name"],
            },
        }

    async def _jit_provision(
        self,
        db: AsyncSession,
        *,
        email: str,
        full_name: str,
        saml_name_id: str | None,
        issuer: str | None,
    ) -> dict[str, Any]:
        """Just-In-Time provisioning: find or create user from IdP attributes."""
        from src.models.user import User

        result = await db.execute(
            select(User).where(User.email == email, User.is_deleted == False)  # noqa: E712
        )
        user = result.scalar_one_or_none()

        is_new = False

        if user:
            # Update full_name if changed at IdP
            if user.full_name != full_name:
                await db.execute(
                    update(User).where(User.id == user.id).values(full_name=full_name)
                )
            # Ensure active
            if not user.is_active:
                await db.execute(
                    update(User).where(User.id == user.id).values(is_active=True)
                )
            await db.flush()
        else:
            # Create new user (auto-verified via SAML)
            user = User(
                email=email,
                full_name=full_name,
                is_active=True,
            )
            db.add(user)
            await db.flush()
            is_new = True

            logger.info("saml_jit_user_created", user_id=str(user.id), email=email)

        return {
            "id": str(user.id),
            "email": user.email,
            "full_name": user.full_name,
            "is_superuser": user.is_superuser,
            "is_new": is_new,
        }

    @staticmethod
    async def _auto_join_workspace(
        db: AsyncSession,
        *,
        user_id: str,
        workspace_id: str,
    ) -> None:
        """Add user to workspace as viewer if not already a member."""
        from src.models.workspace import WorkspaceMember, WorkspaceRole

        existing = await db.execute(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.user_id == user_id,
            )
        )
        if not existing.scalar_one_or_none():
            membership = WorkspaceMember(
                workspace_id=workspace_id,
                user_id=user_id,
                role=WorkspaceRole.VIEWER,
            )
            db.add(membership)
            await db.flush()

    async def generate_saml_metadata(self, *, entity_id: str, acs_url: str) -> str:
        """Generate basic SP metadata XML for IdP configuration.

        This is a minimal metadata document. Production systems should
        include signing certificates and more detailed configuration.
        """
        metadata = f"""<?xml version="1.0" encoding="UTF-8"?>
<md:EntityDescriptor xmlns:md="urn:oasis:names:tc:SAML:2.0:metadata"
    entityID="{entity_id}">
  <md:SPSSODescriptor
      AuthnRequestsSigned="false"
      WantAssertionsSigned="true"
      protocolSupportEnumeration="urn:oasis:names:tc:SAML:2.0:protocol">
    <md:NameIDFormat>urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress</md:NameIDFormat>
    <md:AssertionConsumerService
        Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST"
        Location="{acs_url}"
        index="0"
        isDefault="true" />
  </md:SPSSODescriptor>
</md:EntityDescriptor>"""
        return metadata


# Module-level singleton
saml_auth_service = SAMLAuthService()
