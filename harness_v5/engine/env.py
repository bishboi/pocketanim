"""Keys and settings from files, so they need not be exported by hand: harness_v5/.env.local, then harness_v3's and
harness_v2's (the keys they already have). A variable already set in the environment wins, then the first file that
sets it. Lines are `NAME=value` (`export NAME=value`, quotes and `# comments` allowed). Only the files' names are ever
printed, never their values; the files are git-ignored.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = [ROOT / ".env.local", ROOT.parent / "harness_v3" / ".env.local", ROOT.parent / "harness_v2" / "app" / ".env.local"]


def _value(raw: str) -> str:
    raw = raw.strip()
    if raw[:1] in ("'", '"'):
        q = raw[0]
        end = raw.find(q, 1)
        return raw[1:end] if end > 0 else raw[1:]
    return re.split(r"\s+#", raw, maxsplit=1)[0].strip()


def load() -> list[str]:
    """Sets what the files give and the environment lacks; the names of the files read."""
    read = []
    for f in FILES:
        if not f.exists():
            continue
        read.append(str(f))
        for line in f.read_text().splitlines():
            m = re.match(r"^\s*(?:export\s+)?([A-Z_][A-Z0-9_]*)\s*=(.*)$", line)
            if m and m.group(1) not in os.environ:
                os.environ[m.group(1)] = _value(m.group(2))
    return read
