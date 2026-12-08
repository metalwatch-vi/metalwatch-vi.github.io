# MetalWatch-VI Persistent Playbook Delta Queue

<!--
Persistent staging file for findings captured during daily radar runs that should be
evaluated by the weekly Playbook Delta pass (ops/PROMPT_PLAYBOOK_DELTA.md).
Each bullet is a self-contained technical lead with source, hardware/OS/stack context,
and observed behavior. Remove or archive items once integrated into data/playbook.json.
-->

- [2026-12-08 | baghdady92usa/larp-macos @ 83a825ad | M4 Max 128 GB, macOS 27.2.1, Wine 26.3 + D3DMetal 4.0b3] Per-thread Wine heaps cut 12-thread translation of 244 compute shaders from 123 s to 57 s; adds D3DMetal fence-recheck wait (fence value reached without event signal) + 2^14 loop cap; map-time Rosetta 2 patches for clzero loops and AVX masked stores into watched memory; F10 live toggle across 10 ray families (RT on faults after 3–5 min); 164 pixel shaders using attributeAtVertex refused (330 pipelines incl. cascaded shadows) + ~50 mesh pipelines over 32 KiB.
- [2026-12-08 | srt54558/macbox-gdk @ b7739ae / b58d4e1 | M4 Pro 16c Mac16,8 24 GB, macOS 27.2.1, Series S balanced, MetalWatch #14] Opt-in Metal Hardware RT (MACBOX_METAL_HW_RT=1 MACBOX_METAL_HW_RT_SHADERS=1) measured neutral-to-slower than software BVH4 on M4 Pro while missing rehydrated static world BVH4 chunks; 3-drawable pool exhaustion causes 90–560 ms present_ms stalls under MetalFX FG (8ed3a75/b58d4e1); intra-pass indirect barrier pass-split (prepare_render_indirect, 1166ea8, #3/#4) fixes missing water across all angles.
- [2026-12-08 | 0xjohnnydev/macbox-gdk PR #106 + #71 | M4 Pro 48 GB & M4 Max, yspreen / maaalrey] MACBOX_METAL_BOUNDS_SHADERS keeps Metal Shader Converter bounds checks selectively on CS_IrradianceCache_SpatialFilter_Separable and CS_IrradianceCache_ShadeCopy while keeping FAST_IR=1 globally, resolving #67 night green/rainbow RT flood.
- [2026-12-08 | Animacustoms/ForjaVI_Aleksey_M1Max #16 & AmericasLauncher v2.0.16 @ 45075bb | M1 Max 32 GB & M1 Pro 16 GB] ForjaVI M1 Max fork (#16) lifts ~7.9 -> 15.26 native FPS (1.93x); AmericasLauncher v2.0.16 16 GB patch (lower stream pool + on-disk shader containers, ~1.5 GB less wired RAM) extends 16 GB M1 Pro from ~3.5m OOM to ~23m at ~10 FPS (bank to boat, 0 GPU errors).
