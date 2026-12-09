# MetalWatch-VI Persistent Playbook Delta Queue

<!--
Persistent staging file for verified Apple Silicon engineering leads captured during daily radar runs.
Consumed and drained by the weekly Playbook Delta pass (ops/PROMPT_PLAYBOOK_DELTA.md).
CLEAN-ROOM RULE: Zero game files, binaries, RVAs, hex patch bytes, shader hashes, or internal game shader/function/mission names.
Format: - [YYYY-MM-DD | repo @ SHA/PR | Mac/RAM/OS/stack | Route: Core + <blueprint>] concise measured finding.
-->

- [2026-12-08 | BareMetalVI #1007 & #812 | M1 & M2 Pro 16 GB macOS 27 | Route: shaders-air-agx & darwin-io-tdp-runtime] Quarantined diagnostics pending fix: #1007 isolates a 148-op v_perm_b32 ~10 ms M1 hotspot; #812 macmon trace confirms discrete GPU clock drops (1,320-1,388 MHz -> 444-488 MHz slow mode, doubling GPU frame time 110-145 ms -> 255-335 ms).
- [2026-12-08 | 0xjohnnydev/macbox-gdk PRs #110/#111/#113 & srt54558 PRs #15/#31/#34 | Open PRs pending merge/repro | Route: shaders-air-agx & darwin-io-tdp-runtime] Open PRs to verify once merged: #110 Apple 10 sample-NaN-to-zero bit 32 + bias-as-gradients off; #111 GPU pointer-page miss learning; #113 RGB10A2Unorm -> RG11B10Float fragment packing variants; #31 MACBOX_DRAIN_BEFORE stale indirect dispatch counts; #15 out-of-level Metal image loads -> 0; #34 extend Rosetta masked-store patching to title DLLs.
- [2026-12-08 | AnyPS5-ARM PR #246 | MoltenVK / macOS | Route: darwin-io-tdp-runtime] Open PR to verify on live PS5 Mac build: avoid forced vkQueueWaitIdle stalls under MoltenVK (512-object threshold) by freeing deferred buffers whenever queues are already idle.
