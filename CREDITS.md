# Credits and licenses

Picker-owned code is covered by the [MIT license](LICENSE). The upstream
OpenCode notice is included separately with the patch.

## AI contributors

ChatGPT (OpenAI) helped build and verify the bridge. Gemini (Google), including
Gemini Helium through Antigravity, contributed independent reviews and
identified context optimization opportunities. Individual contributions follow.

ChatGPT (GPT-6.3 Astra, OpenAI) assisted with the picker integration, per-thread ACP session resume, cross-model handoff and automatic turn checkpoints, task tracking across detours and compaction, Unicode streaming and workspace budgets, worker diagnostics forwarding and privacy checks, testing, and documentation.
ChatGPT (GPT-6.2 Sol, OpenAI) assisted with same-turn file discovery, reviewed edits, regression testing, Antigravity catalog validation and refresh tests, thread checkpoint continuation, larger handoffs and direct prompts, Unicode-safe tool excerpts, targeted Sprite Studio reads, MCP result selection, reviewed browser snapshots, direct-turn ACP uploads including Gemini audio and model-specific media limits, local PDF extraction and OCR, and installer prerequisite checks.
It also integrated native project tools into Antigravity child sessions, removed the fixed workspace tool-call limit, added and verified the direct Antigravity CLI quota helper, verified the Helium picker migration, and added native multi-file patch forwarding and matched ACP prompt measurements.
Muse Ember 1.1 Free (opencode) assisted with preserving the user's existing model selection, the read-only `health.py` alignment check, and the metadata-only turn diagnostics log, including tests and documentation.
DeepSeek V4.1 Flash 1214 Free (OpenCode) assisted with the installer readiness and turn limit audits and contributed to earlier work subsequently removed from the project.
DeepSeek V4.1 Flash 1214 Free (OpenCode) reconciled the Neon audit against the 2.6.6 bridge, implemented the verified worker, workspace read pagination, shell-safety, per-grant and diagnostic fixes, and added regression coverage.
Gemini Helium Medium (Google Antigravity) identified repeated tool descriptions and read results for the context optimization experiments.
ChatGPT (GPT-6 Luna, OpenAI) verified how native compaction selects retained history for those experiments.
ChatGPT (GPT-6 Luna, OpenAI) implemented and tested structured local-turn metadata for preserving ACP resume anchors.
ChatGPT (GPT-6 Luna, OpenAI) implemented and tested the memory-only ACP context-status endpoint and scoped lifecycle invalidation for model, agent, location, and completed compaction transitions.
ChatGPT (GPT-6 Luna and GPT-6.2 Sol, OpenAI) implemented and verified local sprite measurements and compared baseline and candidate dispatch costs with synthetic fixtures.

ChatGPT (GPT-6 Luna and GPT-6.2 Sol, OpenAI) streamlined checkpoint and ACP prompt formatting, added resume diagnostics, and measured exact-field preservation with synthetic fixtures.
ChatGPT (GPT-6 Luna and GPT-6.2 Sol, OpenAI) contributed the offline concurrent verification command and its structured receipt.
ChatGPT (GPT-6 Luna and GPT-6.2 Sol, OpenAI) implemented and tested bounded workspace shell evidence and evaluated same-turn duplicate-read references.
ChatGPT (GPT-6 Luna and GPT-6.2 Sol, OpenAI) reproduced and resolved the pinned core typecheck failures.
ChatGPT (GPT-6.2 Sol, OpenAI) implemented and tested live OpenCode MCP inventory discovery, native MCP permission routing, and scoped result sharing; Antigravity Gemini Helium independently reviewed the native registration and permission path.
ChatGPT (GPT-6.2 Sol, OpenAI) drafted the upstream execution-versus-disclosure proposal and verified that automatic catch-up does not carry withheld MCP results.
ChatGPT (GPT-6.2 Sol, OpenAI) tested ACP compaction and lifecycle capabilities, clarified the local compaction receipt, and preserved hosted resume and cross-provider catch-up after that local operation.
ChatGPT (GPT-6.2 Sol, OpenAI) fixed same-chat MCP continuation and verified cross-model recall and isolated stock rollback. ChatGPT (GPT-6 Luna, OpenAI) audited the single-Mac attachment and release checks.
ChatGPT (GPT-6 Luna and GPT-6.2 Sol, OpenAI) prototyped, implemented, and measured scoped checkpoint deltas.
ChatGPT (GPT-6 Luna and GPT-6.2 Sol, OpenAI) separated generated status from replayed conversation text and verified the automatic-memory boundary.

ChatGPT (GPT-6.2 Sol, OpenAI) ported the picker to OpenCode 2.6.6, fixed Antigravity inbox delivery, and verified the isolated service and tool workflows.
ChatGPT (GPT-6 Luna and GPT-6.2 Sol, OpenAI) assisted with the OpenCode 2.4.4 ACP inbox backport and its regression tests and verification.
ChatGPT (GPT-6.1 Terra, OpenAI) assisted with removing unrelated provider-specific integration code and documentation.
ChatGPT (GPT-6.2 Sol, OpenAI) reviewed the release documentation and compared Picker against the published integration below without importing its code.
ChatGPT (GPT-6.2 Sol, OpenAI) verified the experimental installer and prepared the source-only review archive.

## Software used

| Project | What this repository uses |
| --- | --- |
| [codex-imagegen-mcp](https://github.com/ShalomObongo/codex-imagegen-mcp), by ShalomObongo and contributors | The optional image action invokes the existing local MCP installation over stdio. The server handles ChatGPT authentication and generation. |
| [OpenCode](https://github.com/anomalyco/opencode), by Anomaly and contributors | The current `patches/opencode-2.6.6.patch` modifies pinned OpenCode 2.6.6 and includes upstream source in its diff. The upstream MIT notice is preserved in [`patches/LICENSE.opencode`](patches/LICENSE.opencode). |
| [Google Antigravity](https://antigravity.google/) | The build downloads Google's official CLI. The bridge uses its documented [ACP interface](https://antigravity.google/docs/cli/acp/) and leaves authentication and execution to the unmodified agent. Use is subject to Google's [terms](https://antigravity.google/terms/). |
| [Bun](https://github.com/oven-sh/bun), by Oven and contributors | The build downloads Bun to run the patched OpenCode source. See [Bun's license notices](https://github.com/oven-sh/bun/blob/main/LICENSE.md). |
| [PDFKit](https://developer.apple.com/documentation/pdfkit) and [Vision](https://developer.apple.com/documentation/vision), by Apple | The local PDF helper uses these macOS frameworks for text extraction and limited OCR. Their implementations are not bundled. |
| LumenSpriteStudio | The synthetic tile action calls `sprite_apply_pixel_edits` from the user's existing local Sprite Studio MCP installation. No Sprite Studio code or assets are distributed here. |
| [Model Context Protocol](https://modelcontextprotocol.io/specification/2025-06-18) | The tile adapter uses the documented stdio transport and tool methods. |

## Design references

- [OpenCode PR #68406](https://github.com/anomalyco/opencode/pull/68406): reference for surfacing ACP agent models in the model picker and retaining one visible OpenCode session.
- [40960's `acp-full-support` branch](https://github.com/40960/opencode/tree/acp-full-support): reference for per-turn MCP bridge lifetime and approval, denial, and cancellation tests.

No code from these community references was copied into the patch or adapter. If future changes incorporate external code, record the exact source revision, affected files, and license here and retain any required notices alongside the code.

After Picker was developed independently, [Jose Adolfo Galdamez’s OpenCode plugin](https://github.com/JoseGalRe/opencode-plugin-antigravity-acp/tree/90b6ab67efb1786e0863e18dbfa686ad56642d86) informed two later design choices: Gemini by default with an explicit opt-in for Claude, and surfacing official CLI quota inside OpenCode. Picker implements its own catalog marker and quota command; the Terminal quota helper already existed before that comparison. No plugin code, UI components, configuration format, or transport was used. ChatGPT (GPT-6.2 Sol, OpenAI) implemented and tested these Picker changes.

That comparison also prompted Picker to add an opt-in for sending original
PDFs alongside its pre-existing local extraction. No peer PDF implementation
or UI was reused. ChatGPT (GPT-6.2 Sol, OpenAI) implemented Picker’s own
approval, byte limits, and ACP embedded-resource path.

The comparison also prompted support for native conversation forks. ChatGPT
(GPT-6.2 Sol, OpenAI) implemented Picker’s integration with the documented
ACP `session/fork` and verified it with Gemini Helium. Picker uses its own
OpenCode message and binding checks; no peer fork code or vendor-specific
historical-message mapping was reused.

The plugin comparison also prompted adding MP4 attachments. ChatGPT
(GPT-6.2 Sol, OpenAI) extended Picker's existing disclosure and byte
limits using ACP embedded resources; no peer video code, file-staging
fallback, or UI was reused.

The comparison also prompted visible tool progress. ChatGPT (GPT-6.2 Sol,
OpenAI) implemented Picker's own redacted activity cards using upstream
OpenCode tool events. No peer UI, stream adapters, or code were reused.
