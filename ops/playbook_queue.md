# MetalWatch-VI Persistent Playbook Delta Queue

<!--
Persistent staging file for verified Apple Silicon engineering leads captured during daily radar runs.
Consumed and drained by the weekly Playbook Delta pass (ops/PROMPT_PLAYBOOK_DELTA.md).
CLEAN-ROOM RULE: Zero game files, binaries, RVAs, hex patch bytes, shader hashes, or internal game shader/function/mission names.
Format: - [YYYY-MM-DD | repo @ SHA/PR | Mac/RAM/OS/stack | Route: Core + <blueprint>] concise measured finding.
-->

- [2026-12-08 | BareMetalVI #1007 & #812 | M1 & M2 Pro 16 GB macOS 27 | Route: shaders-air-agx & darwin-io-tdp-runtime] Quarantined diagnostics pending fix: #1007 isolates a 148-op v_perm_b32 ~10 ms M1 hotspot; #812 macmon trace confirms discrete GPU clock drops (1,320-1,388 MHz -> 444-488 MHz slow mode, doubling GPU frame time 110-145 ms -> 255-335 ms).
- [2026-12-10 | srt54558 #74/#94/#80 & 0xjohnnydev #121 | M3 Pro 18 GB, M4 Pro 48 GB, M5 Max 36-128 GB | Route: rt-bvh-metalfx-denoised & tbdr-pass-fusion] Quarantined open faults/PRs pending root-cause fix: #74 MetalFX Temporal BIF0 page fault (bilinear clean 27.79 FPS), #94/#121 intermittent kIOGPUCommandBufferCallbackErrorPageFault across 18-128 GB (now instrumented via merged #96 MACBOX_METAL_ERROR_INFO), and open #80 typed-buffer barrier domain (reported rendering regression under load).
- [2026-12-10 | srt54558/macbox-gdk PR #89 (OPEN) | Apple Silicon ARM64 Wine 12 + FEX + ARM64EC | Route: aot-hw-tso-post-rosetta & cpu-wall-hle-offloads] Architecture documented in aot-hw-tso-post-rosetta v1.2; stays queued awaiting real gameplay A/B benchmarks (FPS, frametimes, JIT warm-up) versus Rosetta 2.
