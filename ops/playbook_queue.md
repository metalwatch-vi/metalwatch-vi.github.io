# MetalWatch-VI Persistent Playbook Delta Queue

<!--
Persistent staging file for verified Apple Silicon engineering leads captured during daily radar runs.
Consumed and drained by the weekly Playbook Delta pass (ops/PROMPT_PLAYBOOK_DELTA.md).
CLEAN-ROOM RULE: Zero game files, binaries, RVAs, hex patch bytes, shader hashes, or internal game shader/function/mission names.
Format: - [YYYY-MM-DD | repo @ SHA/PR | Mac/RAM/OS/stack | Route: Core + <blueprint>] concise measured finding.
-->

- [2026-12-08 | BareMetalVI #1007 & #812 | M1 & M2 Pro 16 GB macOS 27 | Route: shaders-air-agx & darwin-io-tdp-runtime] Quarantined diagnostics pending fix: #1007 isolates a 148-op v_perm_b32 ~10 ms M1 hotspot; #812 macmon trace confirms discrete GPU clock drops (1,320-1,388 MHz -> 444-488 MHz slow mode, doubling GPU frame time 110-145 ms -> 255-335 ms).
- [2026-12-11 | BareMetalVI #1084 (OPEN) | M2 Pro 16 GB, M4 Pro 24 GB, M5 Max | Route: mach-vm-uma & cpu-wall-hle-offloads] Runtime BAREMETAL_MIMALLOC=1 global allocator switch awaiting clean non-stalling #1085-free A/B benchmark.
- [2026-12-11 | srt54558 #153 (DRAFT) | Apple M4 10c 24 GB macOS 26 | Route: rt-bvh-metalfx-denoised] Wide-outdoor follow-up pending Tomrun97 fix for FORCE_NON_OPAQUE / DualBackface before PR leaves draft.
