"""One approved, synthetic Sprite Studio action over private MCP stdio."""

import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import stat
import struct
import subprocess
import sys
import tempfile
import zlib

BASE = Path(__file__).resolve().parent
NODE = "/usr/local/bin/node"
SERVER = Path(pwd.getpwuid(os.getuid()).pw_dir) / "Documents/LumenSpriteStudio/mcp-server/dist/index.js"
TILE = "tile.png"
TOOL = "sprite"
EXPECTED_DIGEST = "e5d410afc53d943384f70192aef9a7c6c79eb4e226188bfdd087d42a7fb26b87"
TILE_INPUT = {"path": TILE}


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


BLANK = (
    b"\x89PNG\r\n\x1a\n"
    + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 6, 0, 0, 0))
    + chunk(b"IDAT", zlib.compress(bytes(18)))
    + chunk(b"IEND", b"")
)


def grant_path(work, base=BASE):
    if work.parent != base or not re.fullmatch(r"synthetic-[a-f0-9]{32}", work.name):
        raise ValueError("Expected a scoped picker workspace")
    info = work.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Expected a private picker workspace")
    return base / (work.name + ".grant")


def mcp_result(content, *, error=False):
    result = {"content": [{"type": "text", "text": content}]}
    if error:
        result["isError"] = True
    return result


def tool_response(params, grant, render, record):
    if (not isinstance(params, dict) or params.get("name") != TOOL or
            params.get("arguments") != TILE_INPUT or params.keys() - {"name", "arguments", "_meta"}):
        record("request-out-of-scope")
        return mcp_result("Tool or arguments out of scope", error=True)
    try:
        # Removal is atomic: even simultaneous calls cannot both use this grant.
        grant.rmdir()
    except FileNotFoundError:
        record("no-grant")
        return mcp_result("Denied", error=True)
    except OSError as error:
        record(f"grant-error-{error.errno}")
        return mcp_result("Denied", error=True)
    try:
        digest = render()
    except (OSError, ValueError, KeyError, TypeError, IndexError, subprocess.SubprocessError) as error:
        record(f"render-error-{type(error).__name__}")
        return mcp_result("Synthetic tile verification failed", error=True)
    if digest != EXPECTED_DIGEST:
        record("checksum-mismatch")
        return mcp_result("Synthetic tile verification failed", error=True)
    record("verified")
    return mcp_result(digest)


def call_studio(root, name, arguments):
    calls = [
        {"id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "opencode-antigravity", "version": "1"},
        }},
        {"method": "notifications/initialized"},
        {"id": 2, "method": "tools/call", "params": {"name": name, "arguments": arguments}},
    ]
    data = "".join(json.dumps(dict(jsonrpc="2.0", **call)) + "\n" for call in calls)
    run = subprocess.run(
        [NODE, SERVER], cwd=root, input=data, text=True, capture_output=True,
        env={"HOME": str(root), "SPRITE_MCP_WORKSPACE": str(root),
             "PIXELORAMA_MCP_ALLOWED_DIRS": str(root), "PATH": "/usr/bin:/bin"},
        timeout=12, check=True,
    )
    messages = [json.loads(line) for line in run.stdout.splitlines()]
    replies = [message for message in messages if message.get("id") == 2]
    if len(replies) != 1 or replies[0]["result"].get("isError"):
        raise ValueError("Sprite Studio call failed")
    return json.loads(replies[0]["result"]["content"][0]["text"])


def render_tile(work):
    if any(work.iterdir()):
        raise ValueError("Expected an empty picker workspace")
    with tempfile.TemporaryDirectory(dir=BASE) as temporary:
        root = Path(temporary)
        (root / "blank.png").write_bytes(BLANK)
        colors = [[255, 255, 255, 255], [0, 0, 0, 255]]
        edits = [
            {"x": x, "y": y, "rgba": colors[x ^ y], "expected_rgba": [0] * 4}
            for y in range(2) for x in range(2)
        ]
        result = call_studio(root, "sprite_apply_pixel_edits", {
            "source": "blank.png", "output": TILE, "edits": edits,
        })
        with os.fdopen(os.open(root / TILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as output:
            if not stat.S_ISREG(os.fstat(output.fileno()).st_mode):
                raise ValueError("Expected a regular tile artifact")
            png = output.read(1025)
        digest = hashlib.sha256(png).hexdigest()
        if (digest != EXPECTED_DIGEST or result.get("candidateSha256") != digest or
                result.get("changedPixelCount") != 4 or result.get("stagedOnly") is not True):
            raise ValueError("Unexpected tile artifact")
        if (root / "blank.png").is_symlink() or (root / "blank.png").read_bytes() != BLANK:
            raise ValueError("Source tile changed")
        with (work / TILE).open("xb") as output:
            output.write(png)
        return digest


def serve(work):
    grant = grant_path(work)
    trace = work.with_suffix(".methods")

    def record(event):
        with trace.open("a") as log:
            print(event, file=log)

    while line := sys.stdin.readline(16385):
        if len(line) > 16384 or not line.endswith("\n"):
            raise ValueError("Invalid MCP frame")
        request = json.loads(line)
        method = request.get("method")
        if request.get("jsonrpc") != "2.0" or not isinstance(method, str):
            raise ValueError("Invalid MCP request")
        if method in {"initialize", "tools/list", "tools/call"}:
            record(method)
        if "id" not in request:
            continue
        response = {"jsonrpc": "2.0", "id": request["id"]}
        if method == "initialize":
            version = request["params"]["protocolVersion"]
            response["result"] = {
                "protocolVersion": version if version in {"2024-11-05", "2025-03-26", "2025-06-18"} else "2025-06-18",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "studio", "version": "1"},
            }
        elif method == "tools/list":
            response["result"] = {"tools": [{
                "name": TOOL,
                "description": "Stage synthetic tile.png using Sprite Studio and return its SHA256",
                "inputSchema": {
                    "type": "object", "properties": {"path": {"type": "string", "enum": [TILE]}},
                    "required": ["path"], "additionalProperties": False,
                },
            }]}
        elif method == "tools/call":
            response["result"] = tool_response(request.get("params"), grant, lambda: render_tile(work), record)
        else:
            response["error"] = {"code": -32601, "message": "Unavailable"}
        print(json.dumps(response), flush=True)


if __name__ == "__main__":
    workspace = Path.cwd()
    if sys.argv[1:] != [str(workspace)]:
        raise SystemExit("Expected a scoped picker workspace")
    serve(workspace)
