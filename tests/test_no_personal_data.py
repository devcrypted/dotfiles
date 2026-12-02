"""The repo is public: files that are copied or linked onto machines must hold nothing personal."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOTS = ("home", "seed", "desktop", "presets")
# Example addresses, and the IDs of Cinnamon applets (name@author-domain), which look like email.
ALLOWED_EMAILS = re.compile(
    r"@(example\.(com|org)|users\.noreply\.github\.com|cinnamon\.org|feuerfuchs\.eu)$"
)
CHECKS = {
    "an email address": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    "a path under a user's home folder": re.compile(r"/home/(?!tester\b|user\b|\$)[a-z][a-z0-9_-]+/"),
    "a token or key": re.compile(
        r"gh[pousr]_[A-Za-z0-9]{20,}|xox[abprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}|sk-[A-Za-z0-9]{20,}"
        r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    ),
}


def _files():
    for root in ROOTS:
        for path in sorted(Path(root).rglob("*")):
            if path.is_file() and not path.is_symlink():
                yield path


@pytest.mark.parametrize("path", list(_files()), ids=str)
def test_file_holds_nothing_personal(path: Path):
    try:
        text = path.read_text()
    except UnicodeDecodeError:
        pytest.skip("binary file")
    for what, pattern in CHECKS.items():
        for match in pattern.finditer(text):
            if what == "an email address" and ALLOWED_EMAILS.search(match.group()):
                continue
            # Version strings such as foo@1.2.3 or an npm @scope/pkg are not email addresses.
            if what == "an email address" and not re.search(r"@[\w-]+\.[a-z]{2,}$", match.group()):
                continue
            pytest.fail(f"{path}: contains {what}: {match.group()!r}")
