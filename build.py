"""Create a fresh, private installation. Never launch a service or sign in."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from opencode_version import VERSION, CORE_DIRECTORY

SOURCE = Path(__file__).resolve().parent
UPSTREAM_REVISION = "bd15a6c20e7fc1af357e209f5627f184e644c40c"
ARTIFACTS = {
    "source.tar.gz": (
        f"https://codeload.github.com/anomalyco/opencode/tar.gz/{UPSTREAM_REVISION}",
        "d8b05b91e1fbcac401939061560da90d1c579ff4dd0f1dd5a32aca450694be8b"),
    "bun.tgz": (
        "https://registry.npmjs.org/@oven/bun-darwin-aarch64/-/bun-darwin-aarch64-1.4.4.tgz",
        "be5f17d636d699b2eaa2c1a8ac802c87f0815ccb5fe26cbe63d2395354ae5d0d"),
    "cli.tgz": (
        "https://storage.googleapis.com/antigravity-public/antigravity-cli/1.6.1-5833254750781440/darwin-arm/cli_mac_arm64.tar.gz",
        "9308bbf606a651a87bce3aa554c29aad4f4e3f7cec3af0c1b1099a7446dfccaf"),
}


def digest(path):
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def artifact(cache, name):
    url, expected = ARTIFACTS[name]
    target = cache / name
    if not target.exists():
        with urllib.request.urlopen(url, timeout=90) as src, target.open("xb") as out:
            shutil.copyfileobj(src, out)
    if digest(target) != expected:
        raise SystemExit(f"Checksum mismatch: {name}. Stop and review the source.")
    return target


def binary(archive, member, target):
    with tarfile.open(archive) as tar, target.open("xb") as out:
        shutil.copyfileobj(tar.extractfile(member), out)
    target.chmod(0o700)


def build(root, cache, skip_deps, typecheck=False):
    if root.is_relative_to(SOURCE) or root.exists():
        raise SystemExit("Choose a new directory outside this repository.")
    root.mkdir(mode=0o700, parents=True)
    bridge = root / "bridge"
    cli = bridge / "cli-check"
    cli.mkdir(parents=True)
    for file in ("project_gate.py", "project_handoff.py", "project_tests.py", "sprite_inspect.py", "image_tool.py", "cli-check/toolbox.py", "cli-check/catalog.py",
                 "cli-check/conversation.py", "cli-check/diagnostics.py", "cli-check/live.py", "cli-check/studio.py",
                 "cli-check/fake-chat.py"):
        shutil.copyfile(SOURCE / "bridge" / file, bridge / file)
    subprocess.run(["/usr/bin/xcrun", "swiftc", SOURCE / "bridge/cli-check/pdf-text.swift",
                    "-o", cli / "pdf-text"], check=True)
    for script in ("switch.py", "startup.py", "health.py", "opencode_version.py"):
        shutil.copyfile(SOURCE / script, root / script)
    (cli / "scratch").mkdir(mode=0o700)
    binary(artifact(cache, "bun.tgz"), "package/bin/bun", root / "bun")
    binary(artifact(cache, "cli.tgz"), "antigravity", cli / "antigravity")
    (cli / "agy").symlink_to("antigravity")
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", cli / "antigravity"], check=True)
    with tarfile.open(artifact(cache, "source.tar.gz")) as tar:
        tar.extractall(root, filter="data")
    core = root / CORE_DIRECTORY
    (root / f"opencode-{UPSTREAM_REVISION}").rename(core)
    patch = SOURCE / f"patches/opencode-{VERSION}.patch"
    for flags in (["--check"], [], ["--reverse", "--check"]):
        subprocess.run(["/usr/bin/git", "apply", *flags, patch], cwd=core, check=True)
    manifest = json.loads((SOURCE / "patches/files.json").read_text())
    for name, expected in manifest.items():
        if digest(core / name) != expected:
            raise SystemExit("Unexpected patched file: " + name)
    if not skip_deps:
        build_home = root / "build-home"
        build_home.mkdir()
        env = dict(HOME=str(build_home), PATH=f"{root}:/usr/bin:/bin",
                   TMPDIR=str(build_home), BUN_INSTALL_CACHE_DIR=str(build_home / "cache"))
        workspaces = ["--filter", "@opencode/cli", "--filter", "@opencode/core"]
        if typecheck:
            workspaces.extend(["--filter", "opencode", "--filter", "@opencode/script"])
        subprocess.run([root / "bun", "install", "--frozen-lockfile", "--ignore-scripts",
                        *workspaces], cwd=core, env=env, check=True)
        if typecheck:
            subprocess.run([root / "bun", "run", "typecheck"],
                           cwd=core / "packages/core", env=env, check=True)
    print(f"Verified {len(manifest)} patched files. Installation: {root}")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--cache", type=Path, help="Existing directory of pinned archives")
    verification = parser.add_mutually_exclusive_group()
    verification.add_argument("--skip-deps", action="store_true", help="Verify patch only; no service build")
    verification.add_argument("--typecheck", action="store_true", help="Install additional locked dependencies and typecheck core")
    args = parser.parse_args()
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise SystemExit("This build targets Apple Silicon macOS.")
    if sys.version_info < (3, 12):
        raise SystemExit("Use Python 3.12 or newer to run build.py.")
    tools = subprocess.run(["/usr/bin/xcode-select", "-p"], capture_output=True)
    if tools.returncode:
        raise SystemExit("Install Apple's command line tools with xcode-select --install, then retry.")
    with tempfile.TemporaryDirectory() as temp:
        build(args.destination.resolve(), args.cache or Path(temp), args.skip_deps, args.typecheck)
