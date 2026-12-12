# MetalWatch-VI Persistent Playbook Delta Queue

<!--
Persistent staging file for verified Apple Silicon engineering leads captured during daily radar runs.
Consumed and drained by the weekly Playbook Delta pass (ops/PROMPT_PLAYBOOK_DELTA.md).
CLEAN-ROOM RULE: Zero game files, binaries, RVAs, hex patch bytes, shader hashes, or internal game shader/function/mission names.
Format: - [YYYY-MM-DD | repo @ SHA/PR | Mac/RAM/OS/stack | Route: Core + <blueprint>] concise measured finding.
-->

- [2026-12-08 | BareMetalVI #1007 & #812 | M1 & M2 Pro 16 GB macOS 27 | Route: shaders-air-agx & darwin-io-tdp-runtime] Quarantined diagnostics pending fix: #1007 isolates a 148-op v_perm_b32 ~10 ms M1 hotspot; #812 macmon trace confirms discrete GPU clock drops (1,320-1,388 MHz -> 444-488 MHz slow mode, doubling GPU frame time 110-145 ms -> 255-335 ms).
- [2026-12-11 | BareMetalVI #1084 & #1085 (OPEN) | M2 Pro 16 GB, M4 Pro 24 GB, M5 Max macOS 27 | Route: mach-vm-uma, cpu-wall-hle-offloads & darwin-io-tdp-runtime] #1084 (BAREMETAL_MIMALLOC=1) awaiting clean #1085-free A/B benchmark; #1085 (24 GB M4 Pro CPU-held value-wait ~0.7 s/CB stall, 8/8 repro) awaiting root-cause fix.
- [2026-12-12 | srt54558 #256 / e02ecac & WinMac #20 (OPEN) | M3 Pro 18 GB, M4/M5 Pro 24 GB | Route: shaders-air-agx, rt-bvh-metalfx-denoised & cpu-wall-hle-offloads] #256 agx_fast_valu merge/review watch (strictly gate HW DAZ/FTZ <Apple11); e02ecac 24 GB M5 Pro indirect-RT 6-min page fault & lit-floor denoiser fix; WinMac #20 32x1x1 compute micro-dispatch storm coalescing (37k-43k/5s, 438-564 ms on M3 Pro 18 GB).
