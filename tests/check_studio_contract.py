"""Opt-in Mac preflight: inspect the installed MCP catalog without opening a canvas."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bridge/cli-check"))
from studio import NODE, SERVER


def catalog():
    requests = [
        dict(id=1, method="initialize", params=dict(protocolVersion="2025-06-18",
             capabilities={}, clientInfo=dict(name="picker-preflight", version="1"))),
        dict(method="notifications/initialized"),
        dict(id=2, method="tools/list", params={}),
    ]
    with tempfile.TemporaryDirectory() as home:
        result = subprocess.run(
            ["/usr/bin/sandbox-exec", "-p", "(version 1)(allow default)(deny network*)", NODE, SERVER],
            cwd=home, env=dict(HOME=home, SPRITE_MCP_WORKSPACE=home, PIXELORAMA_MCP_ALLOWED_DIRS=home),
            input="".join(json.dumps(dict(jsonrpc="2.0", **r)) + "\n" for r in requests),
            text=True, capture_output=True, check=True, timeout=15)
    replies = [json.loads(line) for line in result.stdout.splitlines()]
    reply, = [r["result"] for r in replies if r.get("id") == 2]
    return {tool["name"]: tool for tool in reply["tools"]}


if __name__ == "__main__":
    tools = catalog()
    expected = dict.fromkeys(
        "get_animation_tags get_canvas_info get_color get_fps get_frames get_layers "
        "get_palette_colors list_canvases list_palettes sprite_project_info".split(), "")
    expected.update(get_pixel="x y", get_region="x y width height", get_history="limit",
                    get_palette_usage="top", get_layer_markers="frame max_pixels_per_frame",
                    validate_sprite="frame all_layers check_holes check_orphans",
                    check_seamless_tile="tile_width tile_height fix_seams dry_run")
    errors = []
    flags = {"all_layers", "check_holes", "check_orphans", "fix_seams", "dry_run"}
    for name, params in expected.items():
        if name not in tools:
            errors.append(f"{name}: missing")
            continue
        schema = tools[name]["inputSchema"]
        missing = set(schema.get("required", [])) - set(params.split())
        if name == "check_seamless_tile":
            params += " frame"
        if missing:
            errors.append(f"{name}: new required arguments {sorted(missing)}")
        for key in params.split():
            kind = schema["properties"].get(key, {}).get("type")
            if kind != ("boolean" if key in flags else "integer"):
                errors.append(f"{name}.{key}: unexpected type {kind}")
    if errors:
        raise SystemExit("\n".join(errors))
    print(f"{len(expected)} Sprite Studio input contracts passed. No tool calls.")
