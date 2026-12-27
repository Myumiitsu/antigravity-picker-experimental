"""Per-user launchd recovery and model discovery on Desktop launch."""
import fcntl
from pathlib import Path
import os
import plistlib
import subprocess
import sys
import time
import switch as service
from opencode_version import VERSION, desktop_cli

root = service.root
label = "local.opencode.antigravity-picker"
agent = service.home / "Library/LaunchAgents" / (label + ".plist")
domain = "gui/" + str(os.getuid())
pause = root / "paused"


def ready():
    service.host, service.port_number = service.endpoint()
    for path in (desktop_cli(service.cli_home), root / "bun", service.bridge / "agy",
                 service.bridge / "selector.json", service.cwd / "src/server-process.ts"):
        service.require(path.is_file(), "Missing installation component")
    service.require((service.bridge / "scratch").is_dir(), "Missing CLI home")
    service.require(service.cmd("--version").strip() == f"opencode v{VERSION}".encode(), "Unexpected CLI")


def refresh_for_desktop():
    pid = service.desktop_pid()
    if pid is None:
        return
    result = subprocess.run(["/bin/ps", "-p", str(pid), "-o", "lstart="],
                            capture_output=True, text=True, timeout=5, check=False)
    started = result.stdout.strip()
    if result.returncode or not started:
        return
    import runpy
    runpy.run_path(str(service.bridge / "catalog.py"))["refresh_for_launch"](f"{pid} {started}")


def recover():
    if pause.exists():
        return
    pidfile = root / "candidate.pid"
    if pidfile.exists():
        try:
            pid = int(pidfile.read_text())
            if pid > 1:
                os.kill(pid, 0)
                command = subprocess.check_output(["/bin/ps", "-p", str(pid), "-o", "command="], text=True)
                if command.startswith(str(root / "bun") + " "):
                    try:
                        refresh_for_desktop()
                    except Exception:
                        service.note("Catalog refresh failed; check official login and run catalog.py manually.")
                    return
        except (ProcessLookupError, subprocess.CalledProcessError, ValueError):
            pass
    ready()
    url = "http://%s:%s" % (service.host, service.port_number)
    status = service.cmd("service", "status").decode().strip()
    # Never stop an existing Desktop service, even between chat turns.
    if status != "stopped" or pause.exists():
        return
    if service.cmd("service","get","hostname").decode().strip() != service.host:
        return
    if service.cmd("service","get","port").decode().strip() != str(service.port_number):
        return
    import json
    rows = json.loads((service.bridge / "selector.json").read_text())
    child = service.launch(service.host, service.port_number, service.bridge)
    pidfile.write_text(str(child.pid))
    try:
        for delay in (2, 4, 8, 12):
            time.sleep(delay)
            if service.cmd("service","status").decode().strip() != url:
                break
            models = service.inventory()
            current_default = service.default()
            if current_default not in models:
                continue
            try:
                service.check_picker(rows, models)
            except RuntimeError:
                continue
            service.note(f"Picker started on loopback with default {current_default} without replacing a running service.")
            return
        raise RuntimeError("Check service inventory")
    except Exception:
        pause.touch()
        raise


def main(action):
    if action == "enable":
        ready()
        config = dict(Label=label, ProgramArguments=[sys.executable, str(root / "startup.py"), "recover"],
                      WorkingDirectory=str(root), RunAtLoad=True, StartInterval=60,
                      AbandonProcessGroup=True, Umask=0o077)
        agent.parent.mkdir(exist_ok=True)
        with agent.open("xb") as out:
            plistlib.dump(config, out)
        try:
            subprocess.run(["/bin/launchctl", "bootstrap", domain, agent], check=True)
        except Exception:
            agent.unlink()
            raise
        pause.unlink(missing_ok=True)
    elif action == "disable":
        pause.touch()
        if agent.exists():
            with agent.open("rb") as src:
                service.require(plistlib.load(src)["WorkingDirectory"] == str(root), "Different installation")
            subprocess.run(["/bin/launchctl", "bootout", domain + "/" + label], check=True)
            agent.unlink()
    elif action == "recover":
        recover()
    else:
        raise SystemExit("Usage: python3 startup.py enable|disable|recover")


if __name__ == "__main__":
    with (root / "startup.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if sys.argv[1:] == ["recover"]:
                raise SystemExit(0)
            raise
        try:
            main(sys.argv[1] if len(sys.argv) == 2 else "")
        except Exception as exc:
            import traceback
            frames = traceback.extract_tb(exc.__traceback__)
            where = " ".join(f"{f.name}:{f.lineno}" for f in frames if Path(f.filename).parent == root)
            service.note(f"Startup {type(exc).__name__} at {where}; errno={getattr(exc,'errno',None)}")
            raise SystemExit(1)
