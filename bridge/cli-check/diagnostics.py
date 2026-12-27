"""Local, metadata-only diagnostics for Antigravity bridge turns.

Enabled only when PICKER_DIAG_LOG names a file. Records contain event names
and small allowlisted values (booleans, integers, short safe strings such as
model ids, tool names and phases). Prompt text, tool arguments, tool results,
file paths and exception messages are never written. Logging never raises.
"""
import json
import os
import re
import time
from pathlib import Path

_EVENTS = frozenset("""
    turn_start turn_failure handoff agent_error tool_rejected tool_request tool_result
    tool_failed reply_truncated unknown_notice session_created session_resumed selection_confirmed turn_end
    resume_unavailable
""".split())
_COUNTS = {"text_chars", "history", "excerpts", "calls", "limit", "chars", "output_chars", "checkpoint_chars"}
_FLAGS = {"unavailable", "native", "tolerated", "truncated", "missing_read", "checkpoint"}
_VALUES = {
    "mode": {"shared-chat", "toolbox", "project", "synthetic", "offline-memory", "ordinary"},
    "phase": {"prepare", "catalog", "start", "session", "fork", "selection", "prompt",
              "completion", "agent_error", "tool_permission", "tool_update"},
    "error": {"TimeoutError", "ValueError", "KeyError", "TypeError", "JSONDecodeError",
              "FileNotFoundError", "BrokenPipeError", "PermissionError", "OSError"},
    "stop": {"end_turn"},
    "reason": {"no_previous", "missing_binding", "rules_mismatch", "anchor_mismatch",
               "no_capability", "provider_declined", "invalid_record", "acp_state",
               "request", "attachment", "context", "transfer", "binding", "history",
               "catalog", "selector", "workspace", "grant", "rpc_limit", "rpc_protocol",
               "rpc_error", "permission", "tool_result", "tool_update", "update",
               "reply", "session", "model", "completion", "rules"},
}
_MAX_BYTES_DEFAULT = 5_000_000


def _clean(fields):
    clean = {}
    for key, value in fields.items():
        if key in _FLAGS and type(value) is bool:
            clean[key] = value
        elif key in _COUNTS and type(value) is int and 0 <= value <= 2**31-1:
            clean[key] = value
        elif not isinstance(value, str) or len(value) > 80:
            continue
        elif value in _VALUES.get(key, ()):
            clean[key] = value
        elif key == "model" and re.fullmatch(r"(gemini|claude)(-[a-z0-9]+)+-(low|medium|high|xhigh)", value):
            clean[key] = value
        elif key == "tool" and re.fullmatch(r"oc_[a-z0-9_]+|invalid|unknown|propose_pixels", value):
            clean[key] = value
    return clean


def write_record(path, record, limit=_MAX_BYTES_DEFAULT):
    try:
        line = (json.dumps(record, separators=(",", ":")) + "\n").encode()
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size + len(line) > limit:
            os.replace(path, str(path) + ".1")
        with open(path, "ab", opener=_private_open) as stream:
            stream.write(line)
    except Exception:  # noqa: BLE001 - diagnostics must never break a turn
        pass


def _private_open(path, flags):
    return os.open(path, flags | os.O_NOFOLLOW, 0o600)


def diag(event, **fields):
    try:
        target = os.environ.get("PICKER_DIAG_LOG")
        if not target:
            return
        if event not in _EVENTS:
            return
        limit = _MAX_BYTES_DEFAULT
        try:
            limit = int(os.environ.get("PICKER_DIAG_MAX_BYTES", limit))
        except ValueError:
            limit = _MAX_BYTES_DEFAULT
        write_record(Path(target), {"t": int(time.time()), "event": event, **_clean(fields)}, limit)
    except Exception:  # noqa: BLE001
        pass
