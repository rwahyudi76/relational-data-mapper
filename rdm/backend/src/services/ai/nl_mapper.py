"""Natural Language Mapper — converts natural language to mapping config.

Parses user intent from plain English, generates mapping JSON, and
supports iterative refinement with follow-up instructions.

Usage:
    mapper = NLMapper(llm_client)
    config = await mapper.map("Map customer name to full_name, email stays the same")
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

import structlog

logger = structlog.get_logger(__name__)


class LLMClient(Protocol):
    async def complete(self, prompt: str, *, max_tokens: int = 2000) -> str: ...


# ── Data Classes ──────────────────────────────────────────────────────────


@dataclass
class NLMappingResult:
    """Result of natural language mapping conversion."""

    mapping_config: dict[str, Any] = field(default_factory=dict)
    column_mappings: dict[str, Any] = field(default_factory=dict)
    transformations: list[dict[str, Any]] = field(default_factory=list)
    interpretation: str = ""
    confidence: float = 0.0
    ambiguities: list[str] = field(default_factory=list)
    conversation_id: str = ""
    processing_time_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "mapping_config": self.mapping_config,
            "column_mappings": self.column_mappings,
            "transformations": self.transformations,
            "interpretation": self.interpretation,
            "confidence": round(self.confidence, 3),
            "ambiguities": self.ambiguities,
            "conversation_id": self.conversation_id,
            "processing_time_ms": round(self.processing_time_ms, 2),
        }


# ── NL Mapper ─────────────────────────────────────────────────────────────


class NLMapper:
    """Converts natural language instructions to mapping configurations."""

    # Conversation history per session for iterative refinement
    _conversations: dict[str, list[dict[str, str]]] = {}

    def __init__(self, llm_client: LLMClient | None = None) -> None:
        self._llm = llm_client

    async def map(
        self,
        instruction: str,
        *,
        source_columns: list[str] | None = None,
        target_columns: list[str] | None = None,
        conversation_id: str | None = None,
    ) -> NLMappingResult:
        """Convert natural language instruction to mapping config."""
        start = time.monotonic()

        conv_id = conversation_id or str(uuid.uuid4())
        result = NLMappingResult(conversation_id=conv_id)

        # Store instruction in conversation
        history = self._conversations.setdefault(conv_id, [])
        history.append({"role": "user", "content": instruction})

        if self._llm:
            try:
                llm_result = await self._map_with_llm(
                    instruction, source_columns, target_columns, history
                )
                result.mapping_config = llm_result.get("mapping_config", {})
                result.column_mappings = llm_result.get("column_mappings", {})
                result.transformations = llm_result.get("transformations", [])
                result.interpretation = llm_result.get("interpretation", "")
                result.confidence = llm_result.get("confidence", 0.7)
                result.ambiguities = llm_result.get("ambiguities", [])
            except Exception as exc:
                logger.warning("nl_mapping_llm_failed", error=str(exc))
                result = self._map_with_rules(instruction, source_columns, target_columns)
                result.conversation_id = conv_id
        else:
            result = self._map_with_rules(instruction, source_columns, target_columns)
            result.conversation_id = conv_id

        # Store result in conversation
        history.append({
            "role": "assistant",
            "content": json.dumps(result.column_mappings),
        })

        result.processing_time_ms = (time.monotonic() - start) * 1000
        return result

    async def refine(
        self,
        conversation_id: str,
        instruction: str,
        *,
        source_columns: list[str] | None = None,
        target_columns: list[str] | None = None,
    ) -> NLMappingResult:
        """Refine a previous mapping with follow-up instructions."""
        return await self.map(
            instruction,
            source_columns=source_columns,
            target_columns=target_columns,
            conversation_id=conversation_id,
        )

    async def _map_with_llm(
        self,
        instruction: str,
        source_columns: list[str] | None,
        target_columns: list[str] | None,
        history: list[dict[str, str]],
    ) -> dict[str, Any]:
        """Use LLM to convert natural language to mapping config."""
        assert self._llm is not None

        context_parts: list[str] = []
        if source_columns:
            context_parts.append(f"Source columns: {json.dumps(source_columns)}")
        if target_columns:
            context_parts.append(f"Target columns: {json.dumps(target_columns)}")

        # Include conversation history for context
        history_text = ""
        if len(history) > 1:
            for msg in history[:-1]:
                role = msg["role"]
                history_text += f"\n{role.upper()}: {msg['content']}"

        prompt = f"""You are a database mapping assistant. Convert the user's natural language instruction into a mapping configuration.

{chr(10).join(context_parts)}

{f'Previous conversation:{history_text}' if history_text else ''}

USER INSTRUCTION: {instruction}

Respond with a JSON object containing:
{{
  "mapping_config": {{"source_table": "...", "target_table": "..."}},
  "column_mappings": {{"target_col": {{"source_column": "src_col", "default_value": null}}}},
  "transformations": [{{"column": "...", "type": "...", "config": {{}}}}],
  "interpretation": "What I understood from the instruction",
  "confidence": 0.0-1.0,
  "ambiguities": ["List of unclear parts"]
}}
"""
        response = await self._llm.complete(prompt, max_tokens=2000)

        try:
            text = response.strip()
            if "```json" in text:
                text = text.split("```json")[1].split("```")[0].strip()
            elif "```" in text:
                text = text.split("```")[1].split("```")[0].strip()
            return json.loads(text)
        except json.JSONDecodeError as err:
            raise ValueError("Failed to parse LLM response as JSON") from err

    def _map_with_rules(
        self,
        instruction: str,
        source_columns: list[str] | None,
        target_columns: list[str] | None,
    ) -> NLMappingResult:
        """Rule-based NL mapping when LLM is unavailable."""
        result = NLMappingResult()
        instruction_lower = instruction.lower()

        # Parse common patterns
        column_mappings: dict[str, Any] = {}
        transformations: list[dict[str, Any]] = []

        # Pattern: "map X to Y"
        import re

        map_patterns = re.findall(
            r"map\s+['\"]?(\w+)['\"]?\s+to\s+['\"]?(\w+)['\"]?",
            instruction_lower,
        )
        for src, tgt in map_patterns:
            column_mappings[tgt] = {"source_column": src}

        # Pattern: "X stays the same" or "keep X"
        same_patterns = re.findall(
            r"['\"]?(\w+)['\"]?\s+stays?\s+the\s+same",
            instruction_lower,
        )
        same_patterns += re.findall(
            r"keep\s+['\"]?(\w+)['\"]?",
            instruction_lower,
        )
        for col in same_patterns:
            column_mappings[col] = {"source_column": col}

        # Pattern: "rename X to Y"
        rename_patterns = re.findall(
            r"rename\s+['\"]?(\w+)['\"]?\s+to\s+['\"]?(\w+)['\"]?",
            instruction_lower,
        )
        for src, tgt in rename_patterns:
            column_mappings[tgt] = {"source_column": src}

        # Pattern: "uppercase X" / "lowercase X"
        for transform_type in ["uppercase", "lowercase", "trim"]:
            transform_matches = re.findall(
                rf"{transform_type}\s+['\"]?(\w+)['\"]?",
                instruction_lower,
            )
            for col in transform_matches:
                transformations.append({
                    "column": col,
                    "type": transform_type,
                    "config": {},
                })

        # Pattern: "default X to VALUE"
        default_patterns = re.findall(
            r"default\s+['\"]?(\w+)['\"]?\s+to\s+['\"]?([^'\"]+)['\"]?",
            instruction_lower,
        )
        for col, default_val in default_patterns:
            if col in column_mappings:
                column_mappings[col]["default_value"] = default_val.strip()
            else:
                column_mappings[col] = {
                    "source_column": col,
                    "default_value": default_val.strip(),
                }

        # Pattern: "skip X" / "ignore X"
        skip_patterns = re.findall(
            r"(?:skip|ignore|exclude)\s+['\"]?(\w+)['\"]?",
            instruction_lower,
        )

        result.column_mappings = column_mappings
        result.transformations = transformations
        result.interpretation = (
            f"Parsed {len(column_mappings)} column mappings and "
            f"{len(transformations)} transformations from instruction. "
            f"Skipping: {', '.join(skip_patterns) if skip_patterns else 'none'}."
        )
        result.confidence = 0.5 if column_mappings else 0.1

        if not column_mappings:
            result.ambiguities.append(
                "Could not parse any column mappings from the instruction. "
                "Try using patterns like 'map X to Y' or 'rename X to Y'."
            )

        return result

    def clear_conversation(self, conversation_id: str) -> None:
        """Clear conversation history for a session."""
        self._conversations.pop(conversation_id, None)
