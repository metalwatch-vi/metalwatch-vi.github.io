# MetalWatch-VI Persistent Playbook Delta Queue

<!--
Persistent staging file for verified Apple Silicon engineering leads captured during daily radar runs.
Consumed and drained by the weekly Playbook Delta pass (ops/PROMPT_PLAYBOOK_DELTA.md).
CLEAN-ROOM RULE: Zero game files, binaries, RVAs, hex patch bytes, shader hashes, or internal game shader/function/mission names.
Format: - [YYYY-MM-DD | repo @ SHA/PR | Mac/RAM/OS/stack | Route: Core + <blueprint>] concise measured finding.
-->

- [2026-12-08 | BareMetalVI #1007 & #812 | M1 & M2 Pro 16 GB macOS 27 | Route: shaders-air-agx & darwin-io-tdp-runtime] Quarantined diagnostics pending fix: #1007 isolates a 148-op v_perm_b32 ~10 ms M1 hotspot; #812 macmon trace confirms discrete GPU clock drops (1,320-1,388 MHz -> 444-488 MHz slow mode, doubling GPU frame time 110-145 ms -> 255-335 ms).
- [2026-12-08 | AnyPS5-ARM PR #246 | MoltenVK / macOS | Route: darwin-io-tdp-runtime] Open PR to verify on live PS5 Mac build: avoid forced vkQueueWaitIdle stalls under MoltenVK (512-object threshold) by freeing deferred buffers whenever queues are already idle.
- [2026-12-09 | saltignefer/MetalX 8d83d80 & srt54558@beta field reports | M3 Max & M5 Pro 24 GB | Route: rt-bvh-metalfx-denoised & tbdr-pass-fusion & shaders-air-agx] Quarantined pending 2nd-Mac repro & scratch audit: MetalX 8d83d80 self-reported 1440p HW RT (14.9-15.9 p50 FPS, 59.6 ms GPU busy) + 46% async compute queue overlap; srt54558@beta temporary -30-40% FPS regression exact root cause pending landing of upstream fix.
