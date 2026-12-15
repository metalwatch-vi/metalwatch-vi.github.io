# MetalWatch-VI Persistent Playbook Delta Queue

<!--
Persistent staging file for verified Apple Silicon engineering leads captured during daily radar runs.
Consumed and drained by the weekly Playbook Delta pass (ops/PROMPT_PLAYBOOK_DELTA.md).
CLEAN-ROOM RULE: Zero game files, binaries, RVAs, hex patch bytes, shader hashes, or internal game shader/function/mission names.
Format: - [YYYY-MM-DD | repo @ SHA/PR | Mac/RAM/OS/stack | Route: Core + <blueprint>] concise measured finding.
-->

- [2026-12-11 | BareMetalVI #1084 & #1085 (OPEN) | M2 Pro 16 GB, M4 Pro 24 GB, M5 Max macOS 27 | Route: mach-vm-uma, cpu-wall-hle-offloads & darwin-io-tdp-runtime] #1084 (BAREMETAL_MIMALLOC=1) awaiting clean #1085-free A/B benchmark; #1085 (24 GB M4 Pro CPU-held value-wait ~0.7 s/CB stall, 8/8 repro) awaiting root-cause fix.
- [2026-12-15 | srt54558 e02ecac, #321 & #336 (OPEN) | M4 Pro 48 GB, M5 Pro 24/48 GB macOS 27.2.1 | Route: shaders-air-agx, rt-bvh-metalfx-denoised & tbdr-pass-fusion] e02ecac 24 GB M5 Pro indirect-RT 6-min page fault & lit-floor denoiser fix; #321 experimental MACBOX_METAL_ASYNC_COMPUTE=1 :indirect GPU fault follow-up; #336 dim indoor light investigation.
- [2026-12-12 | WinMac #20 (OPEN) | M3 Pro 18 GB, M1 Max | Route: rt-bvh-metalfx-denoised & cpu-wall-hle-offloads] 32x1x1 character-skinning compute micro-dispatch coalescing (37k-43k/5s, 438-564 ms on M3 Pro 18 GB; cascaded shadow and gather compute passes dominate low-ped M1 Max scenes), coalescing PR pending.
