"""Parser for markdown project templates.

A template is plain markdown:

    # Project name

    - [ ] Task title #tag p1 ~30m
      desc: optional description for the task
      dod: optional definition of done
    - [ ] Another task #urgent

Rules:
* The first `# heading` is the default project name.
* Each `- ` / `* ` list item (optionally a `[ ]` checkbox) is a task. Inline
  tokens reuse the quick-add syntax: ``#tag`` (repeatable), ``@project``,
  ``p1``–``p4`` priority, ``~30m`` / ``~1h30m`` estimate.
* Indented `desc:` / `dod:` lines attach a description / definition of done to
  the task above them; any other indented text is appended to the description.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .quickparse import parse_quick_add

_BULLET = re.compile(r"^[-*]\s+(?:\[[ xX]\]\s+)?(.+)$")


@dataclass
class TemplateTask:
    title: str
    tags: list[str] = field(default_factory=list)
    priority: int = 0
    estimate_minutes: int | None = None
    notes: str = ""
    definition_of_done: str = ""


def parse_project_template(text: str) -> tuple[str | None, list[TemplateTask]]:
    """Return (project_name, tasks)."""
    name: str | None = None
    tasks: list[TemplateTask] = []
    current: TemplateTask | None = None

    for raw in (text or "").splitlines():
        if not raw.strip():
            continue
        stripped = raw.strip()

        if name is None and stripped.startswith("#"):
            name = stripped.lstrip("#").strip()
            continue

        bullet = _BULLET.match(stripped)
        low = stripped.lower()

        if bullet:
            parsed = parse_quick_add(bullet.group(1))
            current = TemplateTask(
                title=parsed.title or bullet.group(1).strip(),
                tags=list(parsed.tags),
                priority=parsed.priority or 0,
                estimate_minutes=parsed.estimate_minutes,
            )
            tasks.append(current)
        elif current and (low.startswith("dod:") or low.startswith("done:")):
            current.definition_of_done = stripped.split(":", 1)[1].strip()
        elif current and low.startswith("desc:"):
            current.notes = (current.notes + "\n" + stripped.split(":", 1)[1].strip()).strip()
        elif current and raw[0] in " \t":
            # generic indented continuation -> description
            current.notes = (current.notes + "\n" + stripped).strip()
        # text before the first task (intro paragraphs) is ignored

    return name, tasks
