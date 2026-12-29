"""What a motion message says was seen: its AI labels, their categories, and the motion event made of them."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from .helpers.const import AI_CATEGORIES
from .helpers.entity import normalize_label

# A confidence after a label: ":85%", "=0.85", " 85%", "(85%)". Splitting on it leaves the labels, whatever their text
# (digits and spaces included), in time linear in the memo's length, long runs of spaces aside.
_CONFIDENCE = re.compile(r"\s*(?:[:=]\s*\d+(?:\.\d+)?\s*%?|\(\s*\d+(?:\.\d+)?\s*%?\s*\)|(?<=\s)\d+(?:\.\d+)?\s*%)")


@dataclass(slots=True)
class CameraLastMotionEvent:
    """A camera's latest motion event."""

    event_type: str
    state: str
    last_detection: str
    memo: str | None
    labels: list[str] | None
    matched_labels: list[str] | None
    stored_path: str | None = None


def parse_memo_labels(memo: str) -> set[str]:
    """Return the whole labels in a Blue Iris AI memo, normalized for exact matching.

    A memo lists labels separated by commas, semicolons or pipes, each with an optional confidence:
    "person:85%,car:62%", "person 85%", "Person (85%)", "teddy bear:70%". A label is all its words.
    """
    texts = (text for entry in re.split(r"[,;|\n]+", memo) for text in _CONFIDENCE.split(entry))
    return {label for text in texts if (label := normalize_label(text))}


def match_categories(labels: set[str], allowed: Mapping[str, set[str]]) -> dict[str, list[str]]:
    """Return the labels each category has among these, by its sensor; a category with none is left out."""
    return {category: sorted(seen) for category, wanted in allowed.items() if (seen := labels & wanted)}


def motion_event(memo: str, labels: list[str], matched: Mapping[str, list[str]], at: str) -> CameraLastMotionEvent:
    """Make the event: named by its category, by several, or as motion alone."""
    words = [AI_CATEGORIES[category].word for category in matched]
    event_type = "motion_multi" if matched else "motion"
    if len(matched) == 1:
        [event_type] = matched  # the category's own
    return CameraLastMotionEvent(
        event_type=event_type,
        state=f"{', '.join(words) or 'Motion'} detected",
        last_detection=at,
        memo=memo or None,
        labels=labels or None,
        matched_labels=sorted(set().union(*matched.values())) or None,
    )
