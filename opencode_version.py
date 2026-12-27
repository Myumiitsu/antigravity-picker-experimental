"""Resolve the managed OpenCode CLI that matches the patched source."""
import os
import re
from pathlib import Path

VERSION = "2.6.6"
CORE_DIRECTORY = f"core-{VERSION}"


def desktop_cli(home: Path) -> Path:
    cache = home / "Library/Application Support/rune-opencode.stable/cli"
    directory_name = re.compile(rf"{re.escape(VERSION)}-arm64(?:-[0-9a-f]+)?")
    matches = [
        path for path in cache.glob("*/opencode-cli")
        if directory_name.fullmatch(path.parent.name) and path.is_file() and os.access(path, os.X_OK)
    ]
    if len(matches) != 1:
        raise RuntimeError(f"Expected one managed OpenCode {VERSION} Apple Silicon CLI")
    return matches[0]
