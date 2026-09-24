"""Validate the version-one editor document without rendering HTML."""

import json
import re
from ipaddress import IPv6Address
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from app.services.catalog_errors import CatalogValidationError

MAX_BYTES = 65536
MAX_NODES = 1000
MAX_DEPTH = 8
MAX_TEXT = 50000


def _invalid() -> CatalogValidationError:
    return CatalogValidationError("Invalid structured description")


def _link(value: Any) -> str:
    if (
        not isinstance(value, str)
        or len(value) > 2048
        or any(
            ord(character) < 32 or character.isspace() or character == "\\" for character in value
        )
    ):
        raise _invalid()
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        if parsed.scheme.lower() not in {"http", "https"} or not host:
            raise _invalid()
        if ":" in host:
            IPv6Address(host)
        else:
            ascii_host = host.encode("idna").decode("ascii")
            labels = ascii_host.split(".")
            if len(ascii_host) > 253 or any(
                not re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label)
                for label in labels
            ):
                raise _invalid()
        if (
            "@" in parsed.netloc
            or parsed.netloc.endswith(":")
            or parsed.port is not None
            and not 1 <= parsed.port <= 65535
        ):
            raise _invalid()
    except (UnicodeError, ValueError):
        raise _invalid() from None
    return urlunsplit(
        (parsed.scheme.lower(), parsed.netloc, parsed.path, parsed.query, parsed.fragment)
    )


def validate_document(document: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """Return a canonical, bounded document and its server-derived plain text."""
    try:
        if len(json.dumps(document, ensure_ascii=False).encode("utf-8")) > MAX_BYTES:
            raise _invalid()
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise _invalid() from None
    count = 0
    text_length = 0

    def walk(node: Any, depth: int, parent: str | None) -> tuple[dict[str, Any], str]:
        nonlocal count, text_length
        count += 1
        if count > MAX_NODES or depth > MAX_DEPTH or not isinstance(node, dict):
            raise _invalid()
        kind = node.get("type")
        if kind == "doc":
            if parent is not None or set(node) != {"type", "content"}:
                raise _invalid()
            allowed = {"paragraph", "heading", "bullet_list", "ordered_list"}
        elif kind in {"paragraph", "heading"}:
            if parent not in {"doc", "list_item"}:
                raise _invalid()
            expected = {"type", "content"} if kind == "paragraph" else {"type", "attrs", "content"}
            if set(node) != expected:
                raise _invalid()
            if kind == "heading":
                attrs = node["attrs"]
                if (
                    parent != "doc"
                    or not isinstance(attrs, dict)
                    or set(attrs) != {"level"}
                    or type(attrs["level"]) is not int
                    or attrs["level"] not in {2, 3, 4}
                ):
                    raise _invalid()
            allowed = {"text", "hard_break"}
        elif kind in {"bullet_list", "ordered_list"}:
            if parent not in {"doc", "list_item"} or set(node) != {"type", "content"}:
                raise _invalid()
            allowed = {"list_item"}
        elif kind == "list_item":
            if parent not in {"bullet_list", "ordered_list"} or set(node) != {"type", "content"}:
                raise _invalid()
            allowed = {"paragraph", "bullet_list", "ordered_list"}
        elif kind == "hard_break":
            if parent not in {"paragraph", "heading"} or set(node) != {"type"}:
                raise _invalid()
            return {"type": "hard_break"}, "\n"
        elif kind == "text":
            if (
                parent not in {"paragraph", "heading"}
                or not set(node) <= {"type", "text", "marks"}
                or "text" not in node
                or not isinstance(node["text"], str)
            ):
                raise _invalid()
            value = node["text"]
            text_length += len(value)
            if text_length > MAX_TEXT:
                raise _invalid()
            marks = node.get("marks", [])
            if not isinstance(marks, list) or len(marks) > 4:
                raise _invalid()
            normalized_marks: list[dict[str, Any]] = []
            seen: set[str] = set()
            for mark in marks:
                if not isinstance(mark, dict) or mark.get("type") not in {
                    "bold",
                    "italic",
                    "underline",
                    "link",
                }:
                    raise _invalid()
                mark_type = mark["type"]
                if mark_type in seen:
                    raise _invalid()
                seen.add(mark_type)
                if mark_type == "link":
                    if (
                        set(mark) != {"type", "attrs"}
                        or not isinstance(mark["attrs"], dict)
                        or set(mark["attrs"]) != {"href"}
                    ):
                        raise _invalid()
                    normalized_marks.append(
                        {"type": "link", "attrs": {"href": _link(mark["attrs"]["href"])}}
                    )
                elif set(mark) != {"type"}:
                    raise _invalid()
                else:
                    normalized_marks.append({"type": mark_type})
            normalized_marks.sort(key=lambda item: item["type"])
            result: dict[str, Any] = {"type": "text", "text": value}
            if normalized_marks:
                result["marks"] = normalized_marks
            return result, value
        else:
            raise _invalid()

        children = node.get("content")
        if not isinstance(children, list) or len(children) > MAX_NODES:
            raise _invalid()
        if kind in {"bullet_list", "ordered_list", "list_item"} and not children:
            raise _invalid()
        normalized: list[dict[str, Any]] = []
        texts: list[str] = []
        for child in children:
            if not isinstance(child, dict) or child.get("type") not in allowed:
                raise _invalid()
            item, plain = walk(child, depth + 1, kind)
            normalized.append(item)
            texts.append(plain)
        result = {"type": kind, "content": normalized}
        if kind == "heading":
            result["attrs"] = {"level": node["attrs"]["level"]}
        if kind in {"paragraph", "heading"}:
            return result, "".join(texts)
        if kind == "list_item":
            return result, "\n".join(texts)
        if kind in {"bullet_list", "ordered_list"}:
            return result, "\n".join(
                ("- " if kind == "bullet_list" else f"{index}. ") + line
                for index, line in enumerate(texts, 1)
            )
        return result, "\n".join(texts)

    normalized, plain = walk(document, 1, None)
    if len(json.dumps(normalized, ensure_ascii=False).encode("utf-8")) > MAX_BYTES:
        raise _invalid()
    return normalized, plain


def legacy_document(description: str | None) -> tuple[dict[str, Any], str]:
    """Convert the catalog's plain description to the canonical document."""
    if not description:
        return validate_document({"type": "doc", "content": []})
    return validate_document(
        {
            "type": "doc",
            "content": [
                {
                    "type": "paragraph",
                    "content": [{"type": "text", "text": description}],
                }
            ],
        }
    )
