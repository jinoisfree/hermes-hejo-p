"""Select the Python interpreter recorded by a usable gateway install."""

import json
from pathlib import Path
from typing import Optional


def newest(root: Path) -> Optional[Path]:
    """Return the interpreter from the most recently updated usable install."""
    candidates = []
    for facts in root.glob("installs/*/facts.json"):
        try:
            candidates.append((facts.stat().st_mtime_ns, facts))
        except OSError:
            continue
    candidates.sort(key=lambda candidate: candidate[0], reverse=True)

    for _, facts in candidates:
        try:
            environment = json.loads(facts.read_text())["packages"]["venv"]["environment"]
            python = Path(environment) / "bin/python"
            if python.is_file():
                return python
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return None
