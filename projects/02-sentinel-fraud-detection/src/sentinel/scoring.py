"""Shared decision logic (API and stream consumer)."""

from __future__ import annotations


def risk_level(score: float, threshold: float) -> str:
    """Human-readable band relative to the tuned decision threshold."""
    if score >= threshold:
        return "high"
    if score >= threshold * 0.5:
        return "medium"
    return "low"
