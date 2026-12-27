# Antigravity Picker for OpenCode — experimental

Use Google Antigravity models from OpenCode Desktop's model picker. Keep one
OpenCode chat while switching providers, and let Antigravity use eligible
OpenCode tools through the official `agy acp` agent.

**Experimental · Apple Silicon macOS · OpenCode 2.6.6.** This is an
independent, source-only integration. Start with an isolated rehearsal:
no Google login, no inference, and no change to your running service.

## What makes Picker useful

- **Switch models without starting over.** Start with Antigravity, use
  another provider in the same chat, then switch back. If the original
  Antigravity session is still resumable, Picker returns to it and can
  supply bounded excerpts from the intervening OpenCode conversation.
  It doesn't replay tool actions to reconstruct context. Different chats
  have separate bindings.
- **Control what tool results leave your Mac.** Antigravity can discover
  eligible, model-visible MCP tools already connected to OpenCode. Native
  OpenCode permissions govern execution; a separate approval governs
  sharing the text result with Google. You can save sharing approval for
  a particular tool in a project. Declining sharing keeps that result
  local; it does not undo an action that already ran.
- **Try it before switching your service.** The pinned build, hash check
  and isolated rehearsal let you check the integration first. The
  supervised switcher preserves per-location model defaults and provides
  a return-to-stock path for the supported service setup.

## Build and rehearse first

Prerequisites: Apple Silicon macOS, Apple Command Line Tools, Python 3.12+
and [OpenCode Desktop with its managed 2.6.6 Apple Silicon CLI](https://github.com/anomalyco/opencode/releases/tag/v2.6.6).
The build fetches pinned upstream dependencies, including official
Antigravity CLI **1.6.1** and Bun **1.4.4**. Do not downgrade a working
installation just to try this. Run from the extracted source directory,
choosing a destination that does not exist:

```sh
ROOT="$HOME/Library/Application Support/Antigravity Picker 2.6.6 Experiment"
CLI=$(python3 -B -c 'from pathlib import Path; from opencode_version import desktop_cli; print(desktop_cli(Path.home()))')
"$CLI" --version
PYTHONPATH=bridge python3 -B -m unittest discover -s tests -q
python3 -B build.py "$ROOT" --typecheck
python3 -B health.py --runtime "$ROOT" --skip-service
python3 -B "$ROOT/switch.py" rehearse
```

Run the steps in order and stop on errors. The file check should report
**16/16 runtime files** and **32/32 patched files** matching. Rehearsal uses
synthetic models, a temporary home and a loopback service. Success ends with
`Isolated service registration, picker, authentication and shutdown passed.`

## Optional: test account setup

Use the new build’s private profile. There is no need to sign out of an
existing installation. Complete Google sign-in in the official UI:

```sh
cd "$ROOT/bridge/cli-check"
env HOME="$PWD/scratch" TMPDIR="$PWD/scratch" PATH=/usr/bin:/bin ./agy login
python3 -B catalog.py
```

Catalog discovery does not run inference. Live use consumes your Antigravity
entitlement. Read the [Antigravity terms](https://antigravity.google/terms/),
including supported use (§6), data handling (§§3–5) and third-party model terms
(§8). Prompts, approved attachments, and permitted tool results can be sent to
the hosted service. Keep runtime files, account profiles and logs private.

## Scope and limits

- **Attachments:** Approve sharing from the OpenCode composer. Up to four
  files and 2 MiB after image normalization; the sharing budget is 1 MiB
  for Gemini or 512 KiB for Claude. Images and UTF-8 text/JSON are
  supported; WAV, M4A and MP3 are Gemini-only. PDFs are processed locally:
  only extracted text goes to Google (unlocked PDFs, up to 20 pages and
  64 KiB of output; limited OCR for scanned pages). In an ordinary Gemini
  turn, start with `Share original PDF:` to request approval for the
  complete PDF, including metadata. Helium Medium also supports approved
  original MP4 clips, including audio and metadata. Originals count in full
  toward the 1 MiB sharing budget. Reattach a file for another provider.
- **Compaction:** `/agy-compact` only shortens eligible legacy local handoff
  records. It does not compact Antigravity's hosted history. Exact ACP
  resume can still catch up on eligible turns from other providers; a fresh
  ACP chat respects the local compaction boundary.
- **Compatibility:** Tested on one Apple Silicon Mac with the pinned
  2.6.6 Desktop CLI. Desktop and the authenticated API are in scope;
  Rune Web assets are not bundled. Intel Macs, Windows, Linux and
  newer OpenCode versions are untested.

## Activation and recovery

Rehearsal is the recommended evaluation path. The included switcher was
tested in isolation using the official 2.6.6 Desktop CLI, a real authenticated
loopback service, synthetic chats and a simulated second route. Activation
expects the existing loopback route plus one registered HTTPS route. The
isolated test does not verify live tunnel reachability or Google sign-in. Do not change a listener’s address or authentication to make it
fit. The reference setup contains optional project-specific adapters; generic
operation does not depend on those projects. Set `check_locations` explicitly
in the private `settings.json` if activating on another machine.

If your setup matches, use the existing loopback port in the new runtime’s
private `settings.json` (`host`, `port`, and optional `check_locations`, an
array of absolute paths including home). For example, if the existing port is
49374, use `{"host":"127.0.0.1","port":49374,"check_locations":["/Users/YOUR_ACCOUNT"]}`,
replacing the port and path with your actual values. Create the file privately
and do not overwrite existing settings. Save drafts, let active turns finish,
and run `python3 -B "$ROOT/switch.py" activate` from a separate Terminal. This
can briefly disconnect Desktop. Verify the listener, authentication, model
inventory and per-location defaults afterward. If still running this candidate,
return to stock from an idle Terminal with
`python3 -B "$ROOT/switch.py" restore`. The switcher checks ownership; do not
stop a listener it did not start. Login recovery is optional and should stay
disabled during an initial evaluation.

## Issues and credits

When reporting a bug, include macOS and CLI versions, which step failed,
whether rehearsal passed, and a synthetic reproduction. Omit private paths,
service URLs, prompts, account data and raw logs. See [credits](CREDITS.md)
and the [upstream OpenCode MIT notice](patches/LICENSE.opencode). Picker-owned
code is [MIT-licensed](LICENSE). Google's Antigravity CLI is downloaded
at build time under its own terms; it is not included in this archive.
