"""Deploy-time versioning of the browser modules (Hades P2)."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from scripts.odyssey_web_versioning import version_web_root

WEB = Path(__file__).resolve().parents[1] / "odyssey_web"
COMMIT = "0123456789abcdef0123456789abcdef01234567"


def test_every_module_and_page_reference_is_versioned(tmp_path: Path) -> None:
    root = tmp_path / "web"
    shutil.copytree(WEB, root)
    changed = version_web_root(root, COMMIT)
    assert "index.html" in changed and "app.js" in changed
    page = (root / "index.html").read_text(encoding="utf-8")
    assert f'src="./app.js?v={COMMIT}"' in page and f'href="./styles.css?v={COMMIT}"' in page
    assert f'src="./environment.js?v={COMMIT}"' in page
    assert 'href="./manifest.webmanifest"' in page  # manifest and icons keep no-store
    for module in root.glob("*.js"):
        text = module.read_text(encoding="utf-8")
        assert not re.search(r'from\s*"\./[^"?]+\.js"', text), module.name  # none unversioned
    # The source tree is never touched, and a second pass changes nothing.
    assert "?v=" not in (WEB / "index.html").read_text(encoding="utf-8")
    assert version_web_root(root, COMMIT) == []


def test_commit_must_be_a_git_object_name(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        version_web_root(tmp_path, "../x")
