"""Keep only explicitly supported, entitled model names; never persist raw CLI output."""
import json, os, re, subprocess, tempfile
from pathlib import Path

base = Path(__file__).resolve().parent
_GEMINI_LABELS = {
    "gemini-4-neon": "Gemini Neon",
    "gemini-4-carbon": "Gemini Carbon",
    "gemini-4-hydrogen": "Gemini Hydrogen",
}


def discover():
    home = str(base / "scratch")
    result = subprocess.run([str(base / "agy"), "models"], cwd=home,
        env=dict(HOME=home, TMPDIR=home, PATH="/usr/bin:/bin"),
        capture_output=True, text=True, timeout=30, check=True)
    return parse(result.stdout)

def parse(output):
    rows = {}
    seen = set()
    for line in output.splitlines():
        key, _, label = line.partition("\t")
        m = re.fullmatch(r"((?:gemini|claude)-[a-z0-9]+(?:-[a-z0-9]+)*)-(low|medium|high|xhigh)", key)
        if not m:
            continue
        if key in seen:
            rows.pop(key, None)
            continue
        seen.add(key)
        family, effort = m.groups()
        short_label = _GEMINI_LABELS.get(family)
        if short_label and label.startswith(short_label + " ("):
            label = label.replace("Gemini ", "Gemini 4 ", 1)
        if len(key)>96 or not re.fullmatch(r'[A-Za-z0-9 .-]+ \([A-Za-z]+\)',label) or \
                label.lower().replace('.','-').replace(' ','-').replace('(','').replace(')','')!=key:
            continue
        rows[key] = dict(id=key, family=family, effort=effort, name=label+" · via Antigravity")
    if "gemini-helium-medium" in rows:
        rows = {key: row for key, row in rows.items() if row["family"] != "gemini-4-hydrogen"}
    if not rows:
        raise ValueError("No supported models")
    return rows

def refresh():
    path = base / "selector.json"
    stale = base / "selector.stale"
    try:
        rows=discover()
        with tempfile.NamedTemporaryFile('w',dir=base,delete=False) as tmp:
            json.dump(list(rows.values()),tmp,indent=2)
            tmp.write('\n')
        os.replace(tmp.name,path)
        stale.unlink(missing_ok=True)
    except Exception:
        stale.touch()
        raise
    return rows


def refresh_for_launch(identity):
    last_launch = base / "selector.desktop-launch"
    if (base / "selector.stale").exists():
        return
    if last_launch.exists() and last_launch.read_text() == identity:
        return
    # Recovery holds the startup lock. Record the launch before querying so
    # another recovery tick cannot retry it if this process is interrupted.
    last_launch.write_text(identity)
    return refresh()

if __name__ == "__main__":
    for row in refresh().values():
        print(row["name"])
