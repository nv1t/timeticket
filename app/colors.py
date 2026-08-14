"""A small curated, high-contrast palette for auto-assigning a color to a
freshly created tag/category/project, so picking one isn't a required step."""
from __future__ import annotations

import random

PALETTE = [
    "#4f46e5", "#16a34a", "#f59e0b", "#e11d48", "#0891b2",
    "#9333ea", "#65a30d", "#c2410c", "#0ea5e9", "#db2777",
]


def random_color() -> str:
    return random.choice(PALETTE)
