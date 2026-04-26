"""XML file parser.

Parse XML files using XPath selectors and flatten to tabular rows.
"""

from __future__ import annotations

import io
from typing import Any
from xml.etree import ElementTree as ET  # nosec B405

import structlog

from src.errors import ValidationError

logger = structlog.get_logger(__name__)

# Max XML file size to parse in memory (50 MB)
MAX_XML_SIZE = 50 * 1024 * 1024


def parse_xml(
    content: bytes,
    xpath: str | None = None,
    max_preview_rows: int = 500,
) -> dict[str, Any]:
    """Parse XML file and flatten elements to tabular format.

    Args:
        content: Raw XML bytes.
        xpath: XPath expression to select record elements.
            If None, auto-detects the repeating element.
        max_preview_rows: Maximum rows to return.

    Returns:
        Dict with 'headers', 'rows', 'total_rows', 'xpath_used', 'root_tag'.
    """
    if len(content) > MAX_XML_SIZE:
        raise ValidationError(
            message=f"XML file too large ({len(content)} bytes). Max: {MAX_XML_SIZE} bytes",
            error_code="RDM-5050",
        )

    try:
        tree = ET.parse(io.BytesIO(content))  # nosec B314
    except ET.ParseError as exc:
        raise ValidationError(
            message=f"Invalid XML: {exc}",
            error_code="RDM-5051",
        ) from exc

    root = tree.getroot()
    root_tag = _strip_namespace(root.tag)

    # Determine which elements to extract
    if xpath:
        elements = root.findall(xpath)
        if not elements:
            raise ValidationError(
                message=f"XPath '{xpath}' matched no elements",
                error_code="RDM-5052",
            )
        xpath_used = xpath
    else:
        # Auto-detect: find the most common child element
        elements, xpath_used = _auto_detect_records(root)

    if not elements:
        return {
            "headers": [],
            "rows": [],
            "total_rows": 0,
            "xpath_used": xpath_used,
            "root_tag": root_tag,
        }

    # Flatten each element to a dict
    flat_records = [_flatten_element(el) for el in elements]

    # Collect all unique keys
    all_keys: list[str] = []
    seen_keys: set[str] = set()
    for rec in flat_records:
        for key in rec:
            if key not in seen_keys:
                all_keys.append(key)
                seen_keys.add(key)

    total_rows = len(flat_records)
    preview = flat_records[:max_preview_rows]

    rows = [
        [rec.get(key) for key in all_keys]
        for rec in preview
    ]

    logger.info("xml_parsed", total_rows=total_rows, columns=len(all_keys), xpath=xpath_used)

    return {
        "headers": all_keys,
        "rows": rows,
        "total_rows": total_rows,
        "column_count": len(all_keys),
        "xpath_used": xpath_used,
        "root_tag": root_tag,
    }


def _strip_namespace(tag: str) -> str:
    """Remove XML namespace prefix from a tag. '{ns}tag' -> 'tag'."""
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _auto_detect_records(root: ET.Element) -> tuple[list[ET.Element], str]:
    """Auto-detect the repeating record elements.

    Heuristic: find the child tag that appears most frequently.

    Returns:
        Tuple of (elements, xpath_used).
    """
    # Count direct children by tag
    tag_counts: dict[str, int] = {}
    for child in root:
        tag = _strip_namespace(child.tag)
        tag_counts[tag] = tag_counts.get(tag, 0) + 1

    if not tag_counts:
        # Try one level deeper
        for child in root:
            for grandchild in child:
                tag = _strip_namespace(grandchild.tag)
                tag_counts[tag] = tag_counts.get(tag, 0) + 1

        if tag_counts:
            most_common = max(tag_counts, key=tag_counts.get)  # type: ignore[arg-type]
            # Find parent of these elements
            for child in root:
                elements = list(child.iter())
                matching = [el for el in elements if _strip_namespace(el.tag) == most_common]
                if matching:
                    xpath = f".//{most_common}"
                    return list(root.iter(most_common)), xpath

    if not tag_counts:
        return [], ""

    most_common = max(tag_counts, key=tag_counts.get)  # type: ignore[arg-type]

    # If only 1 occurrence, it's likely a wrapper — go one level deeper
    if tag_counts[most_common] == 1:
        wrapper = root.find(most_common)
        if wrapper is not None and len(list(wrapper)) > 0:
            inner_counts: dict[str, int] = {}
            for child in wrapper:
                tag = _strip_namespace(child.tag)
                inner_counts[tag] = inner_counts.get(tag, 0) + 1

            if inner_counts:
                inner_common = max(inner_counts, key=inner_counts.get)  # type: ignore[arg-type]
                xpath = f"./{most_common}/{inner_common}"
                return list(wrapper.findall(inner_common)), xpath

    xpath = f"./{most_common}"
    return list(root.findall(most_common)), xpath


def _flatten_element(
    element: ET.Element,
    parent_key: str = "",
    separator: str = ".",
) -> dict[str, str | None]:
    """Flatten an XML element to a flat dict.

    Handles:
        - Text content
        - Attributes (prefixed with @)
        - Nested child elements (dot-separated keys)
    """
    result: dict[str, str | None] = {}
    tag = _strip_namespace(element.tag)

    # Add attributes
    for attr_name, attr_value in element.attrib.items():
        key = f"{parent_key}{separator}@{attr_name}" if parent_key else f"@{attr_name}"
        result[key] = attr_value

    children = list(element)

    if not children:
        # Leaf node — add text content
        text = (element.text or "").strip() or None
        key = parent_key if parent_key else tag
        result[key] = text
    else:
        # Has children — recurse
        # Count child tags for array detection
        child_tag_counts: dict[str, int] = {}
        for child in children:
            ctag = _strip_namespace(child.tag)
            child_tag_counts[ctag] = child_tag_counts.get(ctag, 0) + 1

        child_tag_indices: dict[str, int] = {}
        for child in children:
            ctag = _strip_namespace(child.tag)
            child_key = f"{parent_key}{separator}{ctag}" if parent_key else ctag

            # If this tag appears multiple times, add index
            if child_tag_counts[ctag] > 1:
                idx = child_tag_indices.get(ctag, 0)
                child_tag_indices[ctag] = idx + 1
                child_key = f"{child_key}[{idx}]"

            child_flat = _flatten_element(child, child_key, separator)
            result.update(child_flat)

        # Also capture any direct text of parent (mixed content)
        if element.text and element.text.strip():
            text_key = f"{parent_key}{separator}_text" if parent_key else "_text"
            result[text_key] = element.text.strip()

    return result
