#!/usr/bin/env python3
"""Run the fixed offline verification checks and emit one bounded JSON receipt.

The only accepted input is an already-built isolated stage. No caller-provided
commands, shell strings, services, or network operations are supported.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time


REPO = Path(__file__).resolve().parent.parent
TIMEOUT_SECONDS = 900
EXCERPT_BYTES = 1200
MAX_FAILURE_LINES = 12
MAX_FAILURE_LINE_BYTES = 240
# Digest of package/bin/bun from build.py's SHA-pinned Bun 1.4.4 archive.
PINNED_BUN_SHA256 = "0a2237cdcfa0d16ef501d9acca9f0026309ef348bea7393a64e8d1e3609565cc"
FAILURE_LINE = re.compile(
    r"(^FAIL:|^ERROR:|Traceback \(most recent call last\)|"
    r"AssertionError|Error:|error:|not ok |FAILED \(|Ran \d+ tests|"
    r"^\s*\d+ \||^[+-] )",
    re.IGNORECASE,
)


def excerpt(data: bytes, limit: int = EXCERPT_BYTES) -> dict:
    """Keep exact UTF-8-safe head/tail excerpts and report omitted bytes."""
    if len(data) <= limit:
        return {"text": data.decode("utf-8", "replace"), "omitted_bytes": 0}
    head_size = limit // 2
    tail_size = limit - head_size
    return {
        "text": (
            data[:head_size].decode("utf-8", "replace")
            + "\n[… diagnostic bytes omitted …]\n"
            + data[-tail_size:].decode("utf-8", "replace")
        ),
        "omitted_bytes": len(data) - limit,
    }


def failure_lines(stdout: bytes, stderr: bytes) -> list[str]:
    """Retain concise exact diagnostic lines even when they are mid-log."""
    found: list[str] = []
    seen: set[str] = set()
    for data in (stderr, stdout):
        for raw in data.splitlines():
            line = raw.decode("utf-8", "replace")
            if FAILURE_LINE.search(line) and line not in seen:
                seen.add(line)
                encoded = line.encode("utf-8")
                if len(encoded) > MAX_FAILURE_LINE_BYTES:
                    line = encoded[:MAX_FAILURE_LINE_BYTES].decode("utf-8", "ignore") + "…"
                found.append(line)
                if len(found) == MAX_FAILURE_LINES:
                    return found
    # Arbitrary test-runner sentinel messages do not share a standard prefix.
    # Preserve the final stderr lines as well, while retaining the same cap.
    for raw in stderr.splitlines()[-MAX_FAILURE_LINES:]:
        line = raw.decode("utf-8", "replace")
        if line in seen:
            continue
        encoded = line.encode("utf-8")
        if len(encoded) > MAX_FAILURE_LINE_BYTES:
            line = encoded[:MAX_FAILURE_LINE_BYTES].decode("utf-8", "ignore") + "…"
        found.append(line)
        seen.add(line)
        if len(found) == MAX_FAILURE_LINES:
            break
    return found


def validate_stage(value: str) -> tuple[Path, Path]:
    stage = Path(value).expanduser().resolve(strict=True)
    bun = stage / "bun"
    source = stage / "core-2.6.6" / "packages" / "core" / "src" / "transfer.ts"
    manifest = stage / "core-2.6.6" / "package.json"
    if stage == REPO or REPO in stage.parents:
        raise ValueError("stage must be outside the repository")
    runtime = Path.home() / "Library" / "Application Support" / "Antigravity Picker"
    runtime = runtime.resolve()
    if stage == runtime or runtime in stage.parents:
        raise ValueError("stage must not be inside the installed runtime")
    if not bun.is_file() or not os.access(bun, os.X_OK):
        raise ValueError("stage must contain its executable bundled bun")
    with bun.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != PINNED_BUN_SHA256:
        raise ValueError("stage bun does not match the pinned 1.4.4 executable")
    if not source.is_file() or not manifest.is_file():
        raise ValueError("stage must contain the pinned core-2.6.6 transfer source")
    metadata = json.loads(manifest.read_text(encoding="utf-8"))
    if metadata.get("version") != "2.6.6":
        raise ValueError("stage core package is not pinned at version 2.6.6")
    patch_manifest = json.loads((REPO / "patches" / "files.json").read_text(encoding="utf-8"))
    expected_source = patch_manifest.get("packages/core/src/transfer.ts")
    if not expected_source:
        raise ValueError("repository patch manifest does not pin core transfer source")
    with source.open("rb") as stream:
        actual_source = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual_source != expected_source:
        raise ValueError("stage transfer source does not match the repository patch manifest")
    return stage, bun


def run_check(name: str, command: list[str], env: dict[str, str]) -> dict:
    started = time.monotonic()
    try:
        result = subprocess.run(
            command,
            cwd=REPO,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=TIMEOUT_SECONDS,
            check=False,
        )
        code = result.returncode
        out, err = result.stdout or b"", result.stderr or b""
        status = "passed" if code == 0 else "failed"
    except subprocess.TimeoutExpired as exc:
        code = None
        out = exc.stdout or b""
        err = exc.stderr or b""
        status = "timed_out"
    except OSError as exc:
        code = None
        out = b""
        err = str(exc).encode("utf-8", "replace")
        status = "spawn_error"
    elapsed_ms = round((time.monotonic() - started) * 1000)
    row = {
        "name": name,
        "status": status,
        "exit_code": code,
        "elapsed_ms": elapsed_ms,
    }
    if status == "passed":
        summaries = [
            line.decode("utf-8", "replace")
            for data in (err, out)
            for line in data.splitlines()
            if re.match(rb"^(Ran \d+ tests|OK|FAILED \()", line)
        ]
        if summaries:
            row["summary"] = summaries[:3]
    if status != "passed":
        row["stdout"] = excerpt(out)
        row["stderr"] = excerpt(err)
        row["failure_lines"] = failure_lines(out, err)
    return row


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", required=True, help="already-built isolated v2.6.6 stage")
    args = parser.parse_args()
    started = time.monotonic()
    try:
        stage, bun = validate_stage(args.stage)
    except (OSError, ValueError) as exc:
        print(json.dumps({
            "schema": 1,
            "workflow": "picker-local-verification",
            "status": "blocked",
            "reason": str(exc),
        }, ensure_ascii=False, separators=(",", ":")))
        return 2

    with tempfile.TemporaryDirectory(prefix="picker-local-verify-") as temp:
        env = os.environ.copy()
        env["PYTHONPATH"] = str(REPO / "bridge")
        env["TMPDIR"] = temp
        env["BUN_RUNTIME_TRANSPILER_CACHE_PATH"] = str(Path(temp) / "bun-transpiler-cache")
        checks = [
            (
                "python-unit",
                [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-q"],
            ),
            (
                "bun-transfer",
                [str(bun), "tests/transfer.ts", str(stage)],
            ),
        ]

        # These checks have disjoint writes: unittest fixtures use private
        # temporary directories; transfer.ts reads the supplied stage and
        # writes only to its own temporary transfer root, removed in finally.
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [
                pool.submit(run_check, name, command, env)
                for name, command in checks
            ]
            results = [future.result() for future in futures]

    passed = all(row["status"] == "passed" for row in results)
    receipt = {
        "schema": 1,
        "workflow": "picker-local-verification",
        "status": "passed" if passed else "failed",
        "elapsed_ms": round((time.monotonic() - started) * 1000),
        "checks": results,
    }
    print(json.dumps(receipt, ensure_ascii=False, separators=(",", ":")))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
