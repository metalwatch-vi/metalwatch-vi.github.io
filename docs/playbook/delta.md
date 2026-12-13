# MetalWatch-VI Playbook Delta (v3.7)

- **Updated:** `2026-12-13T10:00:00Z` | **Router:** https://metalwatch-vi.github.io/playbook/index.md | **Core Hub:** https://metalwatch-vi.github.io/playbook.md

## What Changed in v3.7

1. v3.7 Core Prune (~104 KB) + 3 Mac-Verified Patterns (WinMac #24, srt54558 #272/#262, vodka-macos 11095dc/c1bdbde & vodka bc10254): serialize libmetalirconverter.dylib (WINMAC_MSC_SERIAL=1 + WINMAC_EARLY_CACHED=1, ~1,150->0 refused pipelines, warm intro 0:47) + Balanced PSO warmup (9f73c02 2.74->1.61 s, avoiding 7d70665 47.14->52.47 s) + runtime_options cache (#262 fixing 50-340+ s battery stalls); zero-Rosetta ARM64 Wine 12 + ARM64EC CrossArchitecture.framework (#272 aeadfef) + Mullion #596/#600/#601 Metal 4 scratch (4 GiB->128 KiB, 4.2 MB->32 KiB); 4K->720p HUD compositor (-28.1 MiB, 0.435->0.195 ms M3 / 0.185 ms M4), typed-view probe (20->0 copies/f), and 16-shard zlib decode cache (62.8->45.1 ms PC, missing in BareMetalVI/srt54558/WinMac).
2. 2 Critical Traps & 1 Compiler Erratum (srt54558 #278/#280/#285, larp #2182/#5225, Mullion #505, vodka b419376): (1) 32 MiB lazy physical-heap chunking (4c0c59c) triggers ~30-32.8 s IOAccelerator wedges until reboot on M3/M4/M5 Max (stopgap MACBOX_METAL_PHYS_CHUNK_MB=0); stage residency before publishing pages; (2) in-pass fragment-UAV memoryBarrierWithResources fails (~45% stale reads) on BOTH MACBOX_METAL4_CMD=1 AND Metal 3 native ARM64 Wine (263/266 vs 266/266 Rosetta); (3) Fields::Flat non-LDS global stores/atomics omitted from s_barrier (live in BareMetalVI lower.rs:1523 & vodka-macos lower.rs:3340), Mullion #505 duplicate nominal argument_buffer_struct, and 16/32 px reflection alignment + 12x12 halo scratch (4,608 B).
3. 2 Negative-Result Shield Entries & Leader-Gap Updates (srt54558 #256/#269/#279, Stefan2142 4b9b494, vodka d29b40a/a446760, BareMetalVI #1023, WinMac #20/#25/#28, zzoko 0027): agx_fast_valu=1 regressed M4 Pro compute +22.63 ms (28.63->51.26 ms, 21.2->14.0 FPS); per-frame cleanup caps bound count not time (94m run: 55/366 >10.5 ms, up to 48.1 ms); VODKA Wave 4 LDS-elision/accept-first-hit/execute_own/size64 sparse-RT reverts; BareMetalVI 8e1e47f sync_named = 86.6% of hold_sync; nobounds_compute (#279) >=1.2 ms/f M4 Pro; KEPT_MIPS_MB=16384 (#25) & M2 Pro 720p+RETINA=0 (#28 114->78 ms GPU); zzoko 0027 D3DMetal RT AS oversize; vodka-macos 27e9e80 compute=64-68% M5 Pro GPU.
4. v3.6 Baseline Retained: MACBOX_METAL_WRITABLE_TEX_HEAPS=0 (#176), typed-buffer invalidation (#211) + per-resource barriers (#252), Metal 4 sparse serialization (AEMONET 0002) & timestamp resolve (#584), WINEMSYNC=1 graduated to mac_verified (WinMac #10), TLAS PreferFastIntersection (#153) & Series S 2/3 (0.667x) parity hygiene.

## Deep Blueprints Status

|Slug|Title|Updated (UTC)|Raw .md|
|:--|:--|:--|:--|
|`mach-vm-uma`|Zero-Copy Guest Physical Memory, Residency & UMA Budgets (v1.5)|`2026-12-13T10:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/mach-vm-uma.md|
|`shaders-air-agx`|Wave64->Wave32, MSC/AIR Codegen, RT/BVH & AGX Errata (v1.5)|`2026-12-13T10:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/shaders-air-agx.md|
|`rt-bvh-metalfx-denoised`|Persistent Console BVH Mirroring, HW RT & MetalFX Reconstruction (v1.4)|`2026-12-13T10:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/rt-bvh-metalfx-denoised.md|
|`cpu-wall-hle-offloads`|Breaking the CPU Wall: Lock-Free Recording, GPU Descriptors & HLE (v1.4)|`2026-12-13T10:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/cpu-wall-hle-offloads.md|
|`tbdr-pass-fusion`|TBDR Pass Fusion, Indirect Splits, Tile Limits & Compression (v1.5)|`2026-12-13T10:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/tbdr-pass-fusion.md|
|`darwin-io-tdp-runtime`|Darwin DirectStorage, Presentation, Fault Recovery & Shared-TDP (v1.5)|`2026-12-13T10:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/darwin-io-tdp-runtime.md|
|`aot-hw-tso-post-rosetta`|Post-Rosetta (macOS 28) Static AOT, HW TSO, Patching & ABI (v1.4)|`2026-12-13T10:00:00Z`|https://metalwatch-vi.github.io/playbook/guides/aot-hw-tso-post-rosetta.md|
