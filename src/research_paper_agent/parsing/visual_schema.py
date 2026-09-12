"""Strict shape checks, not a claim that a visual transcription is correct."""
from __future__ import annotations

import json
from typing import Any

SCHEMA_VERSION = "visual-v2"


def output_spec(kind: str) -> dict[str, Any]:
    common = {
        "content_type": kind,
        "transcription": "Only visible text, preserving numbers and units; no inferred facts",
        "interpretation": "Separate explanation; empty if uncertain",
        "uncertainties": ["Describe unreadable, cropped or ambiguous content; [] if none"],
    }
    if kind == "table":
        common["table"] = {
            "rows": "integer, INCLUDING header rows", "columns": "integer",
            "cells": [{"row": 0, "column": 0, "rowspan": 1, "colspan": 1,
                       "text": "exact cell text (including units and +/-)", "header": True}],
            "caption": "visible caption", "footnotes": ["visible footnote"],
        }
    elif kind == "formula":
        common["formula"] = {
            "latex": "LaTeX without dollar delimiters; escape backslashes in JSON",
            "number": "visible equation number or empty string",
            "variables": [{"symbol": "symbol", "definition": "ONLY if explicitly defined in crop",
                           "source_quote": "Exact visible sentence, also copied into transcription; otherwise OMIT variable"}],
        }
    elif kind == "figure":
        common["figure"] = {
            "caption": "visible caption",
            "nodes": [{"id": "n1", "label": "visible node label"}],
            "edges": [{"source": "n1", "target": "n2", "label": "visible edge label or empty"}],
            "observations": ["Only visually supported relations or trends; no estimated exact values"],
        }
    return common


def validate_visual(value: Any, kind: str) -> list[str]:
    errors: list[str] = []
    if not isinstance(value, dict):
        return ["output must be a JSON object"]
    if value.get("content_type") != kind:
        errors.append("content_type mismatch")
    for key in ("transcription", "interpretation"):
        if not isinstance(value.get(key), str):
            errors.append(f"{key} must be a string")
    if not isinstance(value.get("transcription"), str) or not value["transcription"].strip():
        errors.append("empty transcription")
    if not isinstance(value.get("uncertainties"), list) or any(
        not isinstance(v, str) for v in value.get("uncertainties", [])
    ):
        errors.append("uncertainties must be a string array")
    data = value.get(kind)
    if kind == "ocr":
        return errors
    if not isinstance(data, dict):
        return errors + [f"missing {kind} object"]
    if kind == "table":
        rows, cols = data.get("rows"), data.get("columns")
        if any(type(n) is not int or n < 1 or n > 200 for n in (rows, cols)):
            return errors + ["table dimensions must be integers in [1, 200]"]
        cells = data.get("cells")
        if not isinstance(cells, list) or not cells or len(cells) > 40000:
            return errors + ["table cells missing or oversized"]
        occupied: set[tuple[int, int]] = set()
        for cell in cells:
            if not isinstance(cell, dict):
                errors.append("invalid table cell")
                continue
            r, c, rs, cs = [cell.get(k) for k in ("row", "column", "rowspan", "colspan")]
            if (any(type(n) is not int for n in (r, c, rs, cs)) or
                    r < 0 or c < 0 or rs < 1 or cs < 1 or r + rs > rows or c + cs > cols):
                errors.append("invalid cell coordinates or span")
                continue
            if not isinstance(cell.get("text"), str) or type(cell.get("header")) is not bool:
                errors.append("cell needs text and boolean header")
            slots = {(i, j) for i in range(r, r + rs) for j in range(c, c + cs)}
            if occupied & slots:
                errors.append("overlapping table cells")
            occupied.update(slots)
        if len(occupied) != rows * cols:
            errors.append("table has uncovered cells (include explicit empty cells)")
        if not isinstance(data.get("caption"), str):
            errors.append("table caption must be a string")
        if not isinstance(data.get("footnotes"), list) or any(
            not isinstance(v, str) for v in data.get("footnotes", [])
        ):
            errors.append("table footnotes must be strings")
    if kind == "formula":
        latex = data.get("latex")
        if not isinstance(latex, str) or not latex.strip():
            errors.append("formula latex missing")
        elif latex.count("{") != latex.count("}"):
            errors.append("unbalanced latex braces")
        if isinstance(latex, str) and any(ord(c) < 32 for c in latex):
            errors.append("latex contains control characters: JSON backslashes must be escaped")
        if not isinstance(data.get("number"), str):
            errors.append("formula number must be a string")
        variables = data.get("variables")
        if not isinstance(variables, list) or any(
            not isinstance(v, dict) or not all(isinstance(v.get(k), str) for k in ("symbol", "definition", "source_quote"))
            for v in (variables if isinstance(variables, list) else [])
        ):
            errors.append("invalid variable definitions")
        else:
            text = " ".join(str(value.get("transcription", "")).split())
            for variable in variables:
                quote = " ".join(variable["source_quote"].split())
                if not quote or quote not in text:
                    errors.append("variable definition needs a source quote present in transcription")
    if kind == "figure":
        nodes, edges = data.get("nodes"), data.get("edges")
        if not isinstance(nodes, list) or not isinstance(edges, list):
            return errors + ["figure nodes and edges must be arrays"]
        ids = set()
        for node in nodes:
            if not isinstance(node, dict) or not all(isinstance(node.get(k), str) for k in ("id", "label")):
                errors.append("invalid figure node")
            elif node["id"] in ids:
                errors.append("duplicate figure node id")
            else:
                ids.add(node["id"])
        for edge in edges:
            if (not isinstance(edge, dict) or not all(isinstance(edge.get(k), str)
                    for k in ("source", "target", "label"))):
                errors.append("invalid figure edge")
            elif edge["source"] not in ids or edge["target"] not in ids:
                errors.append("edge references missing node")
        if not isinstance(data.get("caption"), str):
            errors.append("figure caption must be a string")
        if not isinstance(data.get("observations"), list) or any(
            not isinstance(v, str) for v in data.get("observations", [])
        ):
            errors.append("figure observations must be strings")
    return errors


def searchable_transcription(value: dict[str, Any]) -> str:
    """Exclude interpretation from retrieval text; retain exact structured fields."""
    kind = value["content_type"]
    return value["transcription"] + "\n" + json.dumps(value.get(kind, {}), ensure_ascii=False)
