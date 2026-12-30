#!/usr/bin/env python3
"""Version the deployed copy of the browser modules so the browser can cache them.

Deploy-time step for a copy of ``odyssey_web`` (never the source tree): every reference to a
JavaScript module or the stylesheet, in ``index.html`` and in static ``import`` statements,
gains ``?v=<commit>``. The static workflow then serves those files with a long private cache,
and a new deployment changes every URL. The page itself is never cached.

Usage: odyssey_web_versioning.py WEB_ROOT COMMIT
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

_COMMIT = re.compile(r"^[0-9a-f]{7,64}$")
# Static ES module specifiers (`from "./x.js"`, `import "./x.js"`) and page references.
_MODULE_SPECIFIER = re.compile(
    r'((?:\bfrom|^\s*import)\s*["\'])(\./[A-Za-z0-9_./-]+\.js)(["\'])', re.M
)
_PAGE_REFERENCE = re.compile(r'((?:src|href)=")(\./[A-Za-z0-9_./-]+\.(?:js|css))(")')


def version_web_root(web_root: Path, commit: str) -> list[str]:
    """Rewrite the deployed copy in place; return the files that changed.

    Idempotent: an already versioned reference no longer matches the patterns.
    """
    if not _COMMIT.match(commit):
        raise ValueError("commit must be a hexadecimal Git object name")
    suffix = f"?v={commit}"
    changed = []
    for path in sorted([web_root / "index.html", *web_root.glob("*.js")]):
        text = path.read_text(encoding="utf-8")
        pattern = _PAGE_REFERENCE if path.name == "index.html" else _MODULE_SPECIFIER
        rewritten = pattern.sub(lambda m: f"{m.group(1)}{m.group(2)}{suffix}{m.group(3)}", text)
        if rewritten != text:
            path.write_text(rewritten, encoding="utf-8")
            changed.append(path.name)
    return changed


if __name__ == "__main__":
    for name in version_web_root(Path(sys.argv[1]), sys.argv[2]):
        print(name)
