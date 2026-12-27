"""Read-only alignment check: repo vs installed runtime vs running service.

Prints no tunnel URLs, credentials, or process environments. Exit 1 when a
hard invariant fails (file drift, patched-TypeScript mismatch, listener or
candidate mismatch, stale selector, paused recovery, unreachable service).
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from opencode_version import CORE_DIRECTORY, desktop_cli

COMPARE_FILES = (
    "switch.py",
    "startup.py",
    "health.py",
    "opencode_version.py",
    "bridge/cli-check/conversation.py",
    "bridge/cli-check/catalog.py",
    "bridge/cli-check/toolbox.py",
    "bridge/cli-check/diagnostics.py",
    "bridge/cli-check/live.py",
    "bridge/cli-check/studio.py",
    "bridge/cli-check/fake-chat.py",
    "bridge/project_gate.py",
    "bridge/project_handoff.py",
    "bridge/project_tests.py",
    "bridge/sprite_inspect.py",
    "bridge/image_tool.py",
)
DEFAULT_LOCATIONS = ("Documents/Astra", "Documents/PokeType/.worktrees/agy-sprites", "Documents/PokeType")


def load_locations(runtime, home=None):
    """Read settings check_locations, validating it like switch.py."""
    home = (home or Path.home())
    settings = json.loads((runtime / "settings.json").read_text())
    raw = settings.get("check_locations")
    if raw is None:
        return [home, *(home / rel for rel in DEFAULT_LOCATIONS)]
    if not (type(raw) is list and raw
            and all(type(item) is str and item and Path(item).is_absolute() for item in raw)):
        raise ValueError("check_locations must be a nonempty list of absolute paths")
    paths = list(dict.fromkeys(Path(item) for item in raw))
    if not any(path.resolve() == home.resolve() for path in paths):
        raise ValueError("check_locations must include the home directory")
    return paths


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def compare_files(repo, runtime, relpaths=COMPARE_FILES):
    result = {}
    for rel in relpaths:
        source, installed = repo / rel, runtime / rel
        if not source.exists():
            result[rel] = "missing-repo"
        elif not installed.exists():
            result[rel] = "missing-runtime"
        else:
            result[rel] = "match" if sha256(source) == sha256(installed) else "differ"
    return result


def ts_status(manifest, core_root):
    """Return (matched_count, mismatches, newest_mtime) against the runtime core."""
    mismatches, newest = [], 0.0
    for rel, expected in manifest.items():
        target = core_root / rel
        if not target.exists():
            mismatches.append(rel + " (missing)")
            continue
        newest = max(newest, target.stat().st_mtime)
        if sha256(target) != expected:
            mismatches.append(rel)
    return len(manifest) - len(mismatches), mismatches, newest


def summarize_info(info, host, port):
    urls = info.get("urls") or []
    return {
        "version": info.get("version"),
        "pid": info.get("pid"),
        "url_count": len(urls),
        "loopback_registered": f"http://{host}:{port}" in urls,
    }


def count_models(rows):
    return {
        "total": len(rows),
        "antigravity": sum(r.get("providerID") == "antigravity-acp" for r in rows),
        "splash_local": any(r.get("providerID") == "splash-local" for r in rows),
    }


def parse_lstart(text):
    return time.mktime(time.strptime(" ".join(text.split()), "%a %b %d %H:%M:%S %Y"))


def load_endpoint(runtime):
    settings = json.loads((runtime / "settings.json").read_text())
    host, port = settings["host"], settings["port"]
    if host != "127.0.0.1":
        raise ValueError("loopback host required")
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError("invalid port")
    return host, port


def listener_pids(host, port):
    result = subprocess.run(
        ["/usr/sbin/lsof", "-nP", "-t", f"-iTCP@{host}:{port}", "-sTCP:LISTEN"],
        capture_output=True, timeout=5,
    )
    if result.returncode not in (0, 1) or result.stderr:
        raise RuntimeError("lsof failed")
    return {int(pid) for pid in result.stdout.split()}


def process_start(pid):
    out = subprocess.check_output(["/bin/ps", "-o", "lstart=", "-p", str(pid)], text=True, timeout=5)
    return parse_lstart(out)


def api_get(cli, home, route):
    env = {k: os.environ[k] for k in ("USER", "HOME", "LOGNAME", "PATH", "LANG", "TMPDIR", "SHELL") if k in os.environ}
    out = subprocess.check_output([str(cli), "api", "get", "/api/" + route],
                                  env=env, cwd=home, stderr=subprocess.DEVNULL, timeout=20)
    return json.loads(out)


def location_rows(cli, home, route, directory, **query):
    from urllib.parse import urlencode
    result = api_get(cli, home, route + "?" + urlencode({**query, "location[directory]": str(directory)}))
    if result.get("location", {}).get("directory") != str(directory):
        raise RuntimeError("unexpected response location")
    return result["data"]


def git_summary(repo):
    head = subprocess.run(["git", "-C", str(repo), "log", "-1", "--format=%h %s"],
                          capture_output=True, text=True, timeout=10)
    status = subprocess.run(["git", "-C", str(repo), "status", "--porcelain"],
                            capture_output=True, text=True, timeout=10)
    dirty = [line for line in status.stdout.splitlines() if line.strip()] if status.returncode == 0 else ["<git status failed>"]
    return (head.stdout.strip() if head.returncode == 0 else "<no git HEAD>"), dirty


def service_snapshot(runtime, newest_ts_mtime):
    home = Path.home()
    host, port = load_endpoint(runtime)
    cli = desktop_cli(home)
    info = summarize_info(api_get(cli, home, "info"), host, port)
    rows = api_get(cli, home, "model?types=chat")
    rows = rows["data"] if isinstance(rows, dict) else rows
    defaults = {}
    for directory in load_locations(runtime, home):
        if not directory.is_dir():
            continue
        directory = directory.resolve()
        data = location_rows(cli, home, "model/default", directory)
        defaults[str(directory)] = f"{data['providerID']}/{data['id']}"
    listeners = listener_pids(host, port)
    candidate_file = runtime / "candidate.pid"
    candidate = int(candidate_file.read_text()) if candidate_file.exists() else None
    started = process_start(info["pid"]) if info["pid"] else None
    diag = runtime / "diagnostics.jsonl"
    diag_lines = sum(1 for _ in diag.open("rb")) if diag.exists() else 0
    return {
        "endpoint": f"{host}:{port}",
        "info": info,
        "models": count_models(rows),
        "defaults": defaults,
        "listeners": sorted(listeners),
        "candidate_pid": candidate,
        "process_started": time.strftime("%F %T", time.localtime(started)) if started else None,
        "ts_loaded_likely": bool(started and newest_ts_mtime and started >= newest_ts_mtime),
        "selector_stale": (runtime / "bridge/cli-check/selector.stale").exists(),
        "base_selector_stale": (runtime / "bridge/cli-check").exists() and (runtime / "selector.stale").exists(),
        "paused": (runtime / "paused").exists(),
        "diagnostics_lines": diag_lines,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--runtime", type=Path,
                        default=Path.home() / "Library/Application Support/Antigravity Picker")
    parser.add_argument("--skip-service", action="store_true", help="compare files only")
    args = parser.parse_args(argv)
    repo, runtime = args.repo.resolve(), args.runtime.resolve()
    problems = []

    head, dirty = git_summary(repo)
    print(f"repo: {head} ({len(dirty)} dirty file{'s' if len(dirty) != 1 else ''})")
    for line in dirty:
        print(f"  dirty: {line}")

    compared = compare_files(repo, runtime)
    drift = {rel: state for rel, state in compared.items() if state != "match"}
    print(f"files: {len(compared) - len(drift)}/{len(compared)} match runtime")
    for rel, state in sorted(drift.items()):
        print(f"  {state}: {rel}")
        problems.append(f"file {state}: {rel}")

    copy = Path.home() / "Documents/Astra/ANTIGRAVITY-PICKER-HANDOFF.md"
    if (repo / "HANDOFF.md").exists() and copy.exists():
        same = sha256(repo / "HANDOFF.md") == sha256(copy)
        print(f"handoff copy: {'match' if same else 'DIFFER'}")
        if not same:
            problems.append("handoff copy differs from repo HANDOFF.md")

    manifest = json.loads((repo / "patches/files.json").read_text())
    # manifest keys are relative to the core root (packages/core/src/...); resolve directly:
    matched, mismatches, newest_ts = ts_status(manifest, runtime / CORE_DIRECTORY)
    print(f"patched TS: {matched}/{len(manifest)} match runtime core")
    for rel in mismatches:
        print(f"  mismatch: {rel}")
        problems.append(f"patched TS mismatch: {rel}")

    if not args.skip_service:
        if not (runtime / "settings.json").exists():
            print("service: skipped (no installed runtime settings)")
        else:
            try:
                snap = service_snapshot(runtime, newest_ts)
            except Exception as error:  # noqa: BLE001 - report type only, never raw output
                print(f"service: unreachable ({type(error).__name__})")
                problems.append("service unreachable")
            else:
                print(f"service: {snap['endpoint']} version={snap['info']['version']} pid={snap['info']['pid']} "
                      f"urls={snap['info']['url_count']} loopback={snap['info']['loopback_registered']}")
                print(f"  listeners={snap['listeners']} candidate_pid={snap['candidate_pid']} "
                      f"started={snap['process_started']} ts_loaded_likely={snap['ts_loaded_likely']}")
                counts = snap["models"]
                print(f"  models={counts['total']} antigravity={counts['antigravity']} "
                      f"splash_local={counts['splash_local']}")
                for directory, model in snap["defaults"].items():
                    print(f"  default {directory}: {model}")
                print(f"  selector_stale={snap['selector_stale'] or snap['base_selector_stale']} "
                      f"paused={snap['paused']} diagnostics_lines={snap['diagnostics_lines']}")
                if set(snap["listeners"]) != {snap["info"]["pid"]}:
                    problems.append("listener PID does not match service PID")
                if snap["candidate_pid"] is not None and snap["candidate_pid"] != snap["info"]["pid"]:
                    problems.append("running PID is not the recorded candidate")
                if not snap["ts_loaded_likely"]:
                    print("  note: on-disk TypeScript is newer than the running process (restart pending)")
                if snap["selector_stale"] or snap["base_selector_stale"]:
                    problems.append("selector.stale present")
                if snap["paused"]:
                    problems.append("paused file present (recovery suspended)")

    if problems:
        print("RESULT: DRIFT/PROBLEM")
        for problem in problems:
            print(f"  problem: {problem}")
        return 1
    print("RESULT: aligned")
    return 0


if __name__ == "__main__":
    sys.exit(main())
