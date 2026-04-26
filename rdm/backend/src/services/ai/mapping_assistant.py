"""AI Mapping Assistant — suggests column mappings using LLM.

Sends source columns, sample data, and target schema to an LLM to
generate mapping suggestions with confidence scores and reasoning.
Falls back to fuzzy string matching when the LLM is unavailable.

Usage:
    assistant = MappingAssistant(llm_client)
    suggestions = await assistant.suggest(source_columns, target_schema, samples)
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Protocol

import structlog

logger = structlog.get_logger(__name__)


# ── Protocols ─────────────────────────────────────────────────────────────


class LLMClient(Protocol):
    """Protocol for LLM API clients."""

    async def complete(self, prompt: str, *, max_tokens: int = 2000) -> str:
        """Send a prompt and return the completion text."""
        ...


# ── Data Classes ──────────────────────────────────────────────────────────


@dataclass
class MappingSuggestion:
    """A single mapping suggestion for one column pair."""

    source_column: str
    target_column: str
    confidence: float  # 0.0 to 1.0
    reasoning: str = ""
    transformation_hint: str | None = None
    data_type_match: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_column": self.source_column,
            "target_column": self.target_column,
            "confidence": round(self.confidence, 3),
            "reasoning": self.reasoning,
            "transformation_hint": self.transformation_hint,
            "data_type_match": self.data_type_match,
        }


@dataclass
class MappingSuggestionResult:
    """Aggregate result of mapping suggestion."""

    suggestions: list[MappingSuggestion] = field(default_factory=list)
    unmapped_source: list[str] = field(default_factory=list)
    unmapped_target: list[str] = field(default_factory=list)
    method: str = "llm"  # "llm" or "fuzzy"
    processing_time_ms: float = 0.0
    cached: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "suggestions": [s.to_dict() for s in self.suggestions],
            "unmapped_source": self.unmapped_source,
            "unmapped_target": self.unmapped_target,
            "method": self.method,
            "processing_time_ms": round(self.processing_time_ms, 2),
            "cached": self.cached,
        }


# ── Mapping Assistant ────────────────────────────────────────────────────


class MappingAssistant:
    """AI-powered mapping suggestion engine with fuzzy fallback."""

    _cache: dict[str, MappingSuggestionResult] = {}

    # Minimum confidence threshold for fuzzy matching
    _FUZZY_MIN_CONFIDENCE = 0.4

    def __init__(
        self,
        llm_client: LLMClient | None = None,
    ) -> None:
        self._llm = llm_client

    async def suggest(
        self,
        source_columns: list[dict[str, Any]],
        target_schema: dict[str, Any],
        sample_data: list[dict[str, Any]] | None = None,
        *,
        use_cache: bool = True,
    ) -> MappingSuggestionResult:
        """Generate mapping suggestions from source to target."""
        start = time.monotonic()

        # Check cache
        cache_key = self._compute_cache_key(source_columns, target_schema)
        if use_cache and cache_key in self._cache:
            cached = self._cache[cache_key]
            cached.cached = True
            cached.processing_time_ms = (time.monotonic() - start) * 1000
            return cached

        # Try LLM first
        if self._llm:
            try:
                result = await self._suggest_with_llm(
                    source_columns, target_schema, sample_data
                )
                result.processing_time_ms = (time.monotonic() - start) * 1000
                self._cache[cache_key] = result
                return result
            except Exception as exc:
                logger.warning("llm_mapping_failed", error=str(exc))

        # Fallback to fuzzy matching
        result = self._suggest_with_fuzzy(source_columns, target_schema, sample_data)
        result.method = "fuzzy"
        result.processing_time_ms = (time.monotonic() - start) * 1000
        self._cache[cache_key] = result
        return result

    async def _suggest_with_llm(
        self,
        source_columns: list[dict[str, Any]],
        target_schema: dict[str, Any],
        sample_data: list[dict[str, Any]] | None,
    ) -> MappingSuggestionResult:
        """Use LLM to suggest mappings."""
        assert self._llm is not None

        prompt = self._build_prompt(source_columns, target_schema, sample_data)
        response = await self._llm.complete(prompt, max_tokens=3000)
        return self._parse_llm_response(response, source_columns, target_schema)

    def _suggest_with_fuzzy(
        self,
        source_columns: list[dict[str, Any]],
        target_schema: dict[str, Any],
        sample_data: list[dict[str, Any]] | None,
    ) -> MappingSuggestionResult:
        """Fuzzy string matching fallback."""
        result = MappingSuggestionResult()
        target_columns = list(target_schema.get("columns", {}).keys())

        source_names = [
            col["name"] if isinstance(col, dict) else str(col)
            for col in source_columns
        ]

        mapped_targets: set[str] = set()
        mapped_sources: set[str] = set()

        # First pass: exact matches (case-insensitive)
        for src in source_names:
            for tgt in target_columns:
                if src.lower() == tgt.lower() and tgt not in mapped_targets:
                    result.suggestions.append(
                        MappingSuggestion(
                            source_column=src,
                            target_column=tgt,
                            confidence=1.0,
                            reasoning="Exact name match (case-insensitive)",
                        )
                    )
                    mapped_targets.add(tgt)
                    mapped_sources.add(src)
                    break

        # Second pass: fuzzy matches for remaining
        remaining_sources = [s for s in source_names if s not in mapped_sources]
        remaining_targets = [t for t in target_columns if t not in mapped_targets]

        for src in remaining_sources:
            best_match: str | None = None
            best_score: float = 0.0

            src_normalized = self._normalize_column_name(src)

            for tgt in remaining_targets:
                if tgt in mapped_targets:
                    continue

                tgt_normalized = self._normalize_column_name(tgt)

                # Sequence matching
                score = SequenceMatcher(None, src_normalized, tgt_normalized).ratio()

                # Bonus for common patterns
                score += self._pattern_bonus(src, tgt)

                if score > best_score:
                    best_score = score
                    best_match = tgt

            if best_match and best_score >= self._FUZZY_MIN_CONFIDENCE:
                reasoning = self._generate_fuzzy_reasoning(src, best_match, best_score)
                result.suggestions.append(
                    MappingSuggestion(
                        source_column=src,
                        target_column=best_match,
                        confidence=min(best_score, 1.0),
                        reasoning=reasoning,
                    )
                )
                mapped_targets.add(best_match)
                mapped_sources.add(src)

        # Record unmapped columns
        result.unmapped_source = [s for s in source_names if s not in mapped_sources]
        result.unmapped_target = [t for t in target_columns if t not in mapped_targets]

        # Sort by confidence descending
        result.suggestions.sort(key=lambda s: s.confidence, reverse=True)

        return result

    def _build_prompt(
        self,
        source_columns: list[dict[str, Any]],
        target_schema: dict[str, Any],
        sample_data: list[dict[str, Any]] | None,
    ) -> str:
        """Build the LLM prompt for mapping suggestion."""
        source_desc = json.dumps(source_columns, indent=2)
        target_desc = json.dumps(target_schema, indent=2)

        prompt = f"""You are a database mapping expert. Given source columns and a target schema, suggest the best column mappings.

SOURCE COLUMNS:
{source_desc}

TARGET SCHEMA:
{target_desc}
"""
        if sample_data:
            sample_str = json.dumps(sample_data[:5], indent=2)
            prompt += f"""
SAMPLE DATA (first 5 rows):
{sample_str}
"""

        prompt += """
For each mapping, provide:
1. source_column: the source column name
2. target_column: the target column name
3. confidence: 0.0 to 1.0
4. reasoning: why this mapping makes sense
5. transformation_hint: any transformation needed (null if none)

Respond in JSON format as a list of objects.
Only include mappings you are confident about (>= 0.3 confidence).
"""
        return prompt

    def _parse_llm_response(
        self,
        response: str,
        source_columns: list[dict[str, Any]],
        target_schema: dict[str, Any],
    ) -> MappingSuggestionResult:
        """Parse LLM JSON response into MappingSuggestionResult."""
        result = MappingSuggestionResult(method="llm")

        try:
            # Extract JSON from response (handle markdown code blocks)
            text = response.strip()
            if "```json" in text:
                text = text.split("```json")[1].split("```")[0].strip()
            elif "```" in text:
                text = text.split("```")[1].split("```")[0].strip()

            suggestions_data = json.loads(text)
            if not isinstance(suggestions_data, list):
                suggestions_data = [suggestions_data]

            mapped_targets: set[str] = set()
            for item in suggestions_data:
                tgt = item.get("target_column", "")
                if tgt in mapped_targets:
                    continue

                result.suggestions.append(
                    MappingSuggestion(
                        source_column=item.get("source_column", ""),
                        target_column=tgt,
                        confidence=float(item.get("confidence", 0.5)),
                        reasoning=item.get("reasoning", ""),
                        transformation_hint=item.get("transformation_hint"),
                    )
                )
                mapped_targets.add(tgt)

        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            logger.warning("llm_response_parse_failed", error=str(exc))
            # Fallback to fuzzy
            return self._suggest_with_fuzzy(source_columns, target_schema, None)

        # Determine unmapped columns
        source_names = {
            (col["name"] if isinstance(col, dict) else str(col))
            for col in source_columns
        }
        target_names = set(target_schema.get("columns", {}).keys())
        mapped_sources = {s.source_column for s in result.suggestions}
        mapped_tgts = {s.target_column for s in result.suggestions}

        result.unmapped_source = list(source_names - mapped_sources)
        result.unmapped_target = list(target_names - mapped_tgts)

        return result

    @staticmethod
    def _normalize_column_name(name: str) -> str:
        """Normalize column name for comparison."""
        import re

        # Remove common prefixes
        name = re.sub(r"^(tbl_|col_|fld_|f_|t_)", "", name, flags=re.IGNORECASE)
        # Replace separators with spaces
        name = re.sub(r"[-_.]", " ", name)
        # Lowercase
        return name.lower().strip()

    @staticmethod
    def _pattern_bonus(source: str, target: str) -> float:
        """Extra score for common naming pattern matches."""
        bonus = 0.0

        src_lower = source.lower()
        tgt_lower = target.lower()

        # Common abbreviation patterns
        abbreviations = {
            "id": ["identifier", "id"],
            "num": ["number", "num", "no"],
            "desc": ["description", "desc"],
            "qty": ["quantity", "qty"],
            "amt": ["amount", "amt"],
            "dt": ["date", "dt"],
            "ts": ["timestamp", "ts"],
            "nm": ["name", "nm"],
            "addr": ["address", "addr"],
            "tel": ["telephone", "phone", "tel"],
            "email": ["email", "e_mail", "email_address"],
            "fname": ["first_name", "firstname"],
            "lname": ["last_name", "lastname"],
        }

        for _key, variants in abbreviations.items():
            if any(v in src_lower for v in variants) and any(
                v in tgt_lower for v in variants
            ):
                bonus += 0.2
                break

        # Both contain "id" at the end
        if src_lower.endswith("id") and tgt_lower.endswith("id"):
            bonus += 0.1

        return bonus

    @staticmethod
    def _generate_fuzzy_reasoning(source: str, target: str, score: float) -> str:
        """Generate human-readable reasoning for fuzzy matches."""
        if score >= 0.9:
            return f"Very high string similarity ({score:.0%}) between '{source}' and '{target}'"
        if score >= 0.7:
            return f"High similarity ({score:.0%}). Names appear semantically related."
        if score >= 0.5:
            return f"Moderate similarity ({score:.0%}). Review recommended."
        return f"Low similarity ({score:.0%}). Likely pattern-based match."

    @staticmethod
    def _compute_cache_key(
        source_columns: list[dict[str, Any]],
        target_schema: dict[str, Any],
    ) -> str:
        """Compute a deterministic cache key for a source-target combo."""
        data = json.dumps(
            {"source": source_columns, "target": target_schema},
            sort_keys=True,
            default=str,
        )
        return hashlib.sha256(data.encode()).hexdigest()
