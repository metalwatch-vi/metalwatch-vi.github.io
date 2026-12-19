# MetalWatch-VI Persistent Playbook Delta Queue

<!--
Persistent staging file for verified Apple Silicon engineering leads captured during daily radar runs.
Consumed and drained by the weekly Playbook Delta pass (ops/PROMPT_PLAYBOOK_DELTA.md).
CLEAN-ROOM RULE: Zero game files, binaries, RVAs, hex patch bytes, shader hashes, or internal game shader/function/mission names.
Format: - [YYYY-MM-DD | repo @ SHA/PR | Mac/RAM/OS/stack | Route: Core + <blueprint>] concise measured finding.
Drained 2026-12-19 into Playbook v3.10 (Schema 2.1, 8 Blueprints). Only open/unverified watches retained below.
-->

- [2026-12-11 | BareMetalVI #1084 & #1085 (OPEN) | M2 Pro 16 GB, M4 Pro 24 GB, M5 Max macOS 27 | Route: mach-vm-uma, cpu-wall-hle-offloads & darwin-io-tdp-runtime] #1084 (BAREMETAL_MIMALLOC=1) awaiting clean #1085-free A/B benchmark; #1085 (24 GB M4 Pro CPU-held value-wait ~0.7 s/CB stall, 8/8 repro) awaiting root-cause fix.
- [2026-12-15 | srt54558 e02ecac, #321 & #336 (OPEN) | M4 Pro 48 GB, M5 Pro 24/48 GB macOS 27.2.1 | Route: shaders-air-agx, rt-bvh-metalfx-denoised & tbdr-pass-fusion] #321 experimental MACBOX_METAL_ASYNC_COMPUTE=1 :indirect GPU fault follow-up; #336 dim indoor light investigation.
- [2026-12-12 | WinMac #20 (OPEN) | M3 Pro 18 GB, M1 Max | Route: rt-bvh-metalfx-denoised & cpu-wall-hle-offloads] 32x1x1 character-skinning compute micro-dispatch coalescing (37k-43k/5s, 438-564 ms on M3 Pro 18 GB; cascaded shadow and gather compute passes dominate low-ped M1 Max scenes), coalescing PR pending.
- [2026-12-19 | WinMac #331 (OPEN) | Mac mini M6 16 GB & M5 Air 16 GB macOS 27 | Route: mach-vm-uma] 16 GB M5 Air main 33cc2ca regression (governor stuck 93-214 MiB over 11.10 GiB thrashing mips) and uncapped elastic stream budget with RAYS=1 dropping textures after ~1m; awaiting capped cut and stagnation stop fix.
- [2026-12-18 | WinMac #345, #355 & #371 (OPEN) | M4 Max 36 GB & M4/M5 Pro 48 GB macOS 27 | Route: mach-vm-uma & aot-hw-tso-post-rosetta] #345: zlib_rs AVX2 copy_match_help<32> inflating directly into write-watched 64 KiB PAGE_READONLY guest pages under Rosetta triggers 0xc0000005. #355: mutating NSMutableArray during fast enumeration in prune_empty_tex_heaps crashes after ~2h49m. #371: wrap_writable restoring PAGE_READONLY without holding watch locks races into unhandled write faults.
- [2026-12-17 | WinMac #276 (OPEN) | Apple Silicon Rosetta 2 Wine+Direct Metal | Route: aot-hw-tso-post-rosetta] Blind byte-pattern scanning of guest code sections to hot-patch x86 AVX masked-store instructions (vpmaskmovd/vpmaskmovq/vmaskmovps/vmaskmovpd) with jmp rel32 + nop trampolines can trigger rosetta error: unexpectedly need to EmulateForward deadlock after 30-100m.
- [2026-12-19 | vodka-macos #32 (OPEN) | M5 Pro 48 GB macOS 27.3 CrossArch | Route: aot-hw-tso-post-rosetta] CrossArch Rosetta assertion (CodeFragmentKind::InvalidJit in TranslationCacheJit.cpp:200) freezes mid-session on macOS 27.3; awaiting root cause.
- [2026-12-19 | WinMac #391 (CLOSED doc gap) | M4 16 GB macOS 26.0.1 | Route: shaders-air-agx] macOS 26.0.1 M4 16 GB hit integer divide-by-zero inside Metal adjustPixelFormatForiOSDevice on pixel format 651; keep documented as open macOS 26.0.1 gap.
- [2026-12-19 | FDS v0.2.2 (OPEN) | M1-M4 macOS 15-26 | Route: mach-vm-uma & shaders-air-agx] Sparse texture atlases need fault-free upload on macOS 15-26; awaiting upstream verification traces.
- [2026-12-18 | AnyPS5-ARM #271/#273/#274/#275 (OPEN) | Apple Silicon macOS | Route: shaders-air-agx & darwin-io-tdp-runtime] #273: 431k-word SPIR-V compute modules overflow macOS 512 KiB worker stacks during MoltenVK translation (needs 64 MiB helper stack). #275: dropping MoltenVK forced always_inline cuts compute compile 57 s -> 32 s. #271: clamping host Vulkan mip count to texture extent max prevents MTLTextureDescriptor aborts. #274: avoid dladdr in macOS worker samplers.
