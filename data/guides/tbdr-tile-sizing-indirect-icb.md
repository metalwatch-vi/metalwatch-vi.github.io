# TBDR Tile Sizing, Indirect Barrier Ladders & GPU-Counted ICBs (M1-M6)

> **Blueprint `v1.0` · `Playbook v3.18` · `Schema 2.1` (Updated 2027-01-02):** Losslessly split from `tbdr-pass-fusion.md` (indirect barrier ladders, `MoltenVK #2893/#2841` encoder retention/hoisting, `Mullion #818` GPU-counted ICBs, `Apple7`/`Apple8` mesh-draw fusion & compute pull, bilateral/gather micro-passes, and fanless Air negative ICB ABBA) and expanded with Playbook v3.18 primary audits: Welch-gated per-pass TBDR `tile-kinds.h` survey protocol (`WinMac #948`, `Hayt #200`), exact `Apple7-10` MSAA tile & explicit/implicit imageblock hardware limits (Apple Metal Feature Set Tables Oct 23, 2026), and full-SIMD `8x8` vs half-SIMD `8x2` compute dispatch sizing (`Hayt #212`). Hardware limits are `apple_docs`/`guest_exact`; console baselines are `mac_verified` (`FG=0`); adjacent Vulkan/D3D12 benchmarks are `mac_verified_adjacent`. For core TBDR pass fusion, format expansion, `setColorAttachmentMap:`, `DiscardResource`, and MSAA resolve dedup, see sibling blueprint **`tbdr-pass-fusion.md`**.

---

## 1. Welch-Gated Per-Pass TBDR `tile_kinds` Survey Protocol (`WinMac #948`, `Hayt #200`)

### Revising Blanket `tileWidth = tileHeight = 0` Advice
Blanket forcing `16x16` tiles globally quadruples tile count and hurts large simple passes, which previously motivated blanket `tileWidth = tileHeight = 0` advice. However, empirical per-pass A/B surveys on `Apple9` (M3/M4 Max) prove that draw-heavy, multi-MRT, or high-register render passes benefit substantially from explicit `16x16` or `32x16` tile sizing when gated statistically per pass bucket.

### Official `Apple7-10` TBDR Tile & Imageblock Hardware Limits (`apple_docs`, Feature Set Tables Oct 23, 2026)

| Hardware Limit | `Apple7` (M1) / `Apple8` (M2) | `Apple9` (M3/M4) | `Apple10` (M5) / `Apple11` (M6) |
| :--- | :---: | :---: | :---: |
| Max tile size (`1x` / `2x` MSAA) | **`32x32`** | **`32x32`** | **`32x32`** |
| Max tile size (`4x` MSAA, `Apple5+`) | **`32x16`** | **`32x16`** | **`32x16`** |
| Max tile size (`8x` MSAA, `Apple10+`) | n/a (4x max) | n/a (4x max) | **`16x16`** |
| **Explicit imageblock limit** (`64 B/px` max) | **`32 KB`** | **`32 KB`** | **`32 KB`** |
| **Implicit imageblock limit** (`128 B/px` max) | **`128 KB`** | **`256 KB`** | **`256 KB`** |

*(Shared-pool Footnote 6 rule: `imageblock_bytes + threadgroup_bytes <= cap`; explicit imageblock + threadgroup <= `32 KB` across all M1-M6.)*

### Statistical Per-Pass Survey Protocol (`WinMac #948` & `Hayt #200`, `mac_verified`)
1. **Alternating Live Survey (`WINMAC_METAL_TILE_SURVEY=1 WINMAC_METAL_GPU_TIMES=1`):** Cycle render-pass tile sizes across `32x32`, `16x16`, and `32x16` every second over 4 consecutive 30 s gameplay blocks (`3,132` frames, excluding startup/loading block 0) so scene/camera drift cancels symmetrically.
2. **Exact Collision-Free Bucket Key (`tile_kinds_side()`):** Key each pass by the 6-tuple `{w, h, color_count, has_depth, draws / 2, (inst >= 3) + (inst >= 11)}` mapping to tile mode (`0 = 32x32`, `1 = 16x16`, `2 = 32x16`).
3. **Welch Promotion Gate (`WinMac #948`, M4 Max 32c 36 GB, macOS 27.2.1):** Promote a bucket ONLY when **`n >= 20`** samples per tile size, **`>= 3%` speedup** vs `32x32`, and **Welch `z >= 2.5`** (observed `z = 2.5 - 10.9`).
   - **`WinMac #948` (`1008x630 -> 1728x1080` Balanced FSR 4.1, `126 -> 153` unique entries):** 27 new buckets (`23` at `1008x630`, `2` at `640x2560`, `1` at `190x118`, `1` at `994x624`) saved **`-0.753 ms/frame`** new (**`-0.923 ms/frame`** total including `-0.170 ms/frame` across 29 shared shadow/output buckets; >5x coverage improvement).
   - **`Hayt #200` (merged, M4 Max 64 GB, `FG=0` warm ABBA, `126 -> 162` classes):** Added 36 zero-collision 16:9 buckets (`1472x828`, `1600x900`, `1120x630`), verified **bit-exact across `16,994` pixels** (`32x32`/`16x16`/`32x16` via `tile-kinds.sh`):
     - `1600x900` MetalFX: **`+0.57 med (+1.55%) / +0.43 mean (+1.16%) FPS`**, **`-0.45 / -0.40 ms` GPU** (`0` GPU errors, `0` hitches).
     - `1472x828` FSR4: **`+0.18 med (+0.47%) / +0.26 mean (+0.70%) FPS`**, **`-0.15 / -0.10 ms` GPU**.

---

## 2. Full-SIMD `8x8` vs Half-SIMD `8x2` Compute Dispatch Sizing (`Hayt #212`, `mac_verified`)

- **Half-SIMD Underpopulation Mechanism:** Apple Silicon AGX executes `32`-lane SIMD32 wavefronts. Dispatching an **`8x2` (`16`-thread)** threadgroup underpopulates a 32-lane SIMDgroup, leaving **16 lanes permanently inactive** on every issue cycle (do **NOT** assume a guaranteed 50% throughput penalty; actual pass cost depends on ALU vs memory/texture latency and occupancy).
- **Measured Pass Win (`Hayt #212`, merged, Apple10 M5, always-on Apple7-10+):** Switching `160x90` `ambient_gather` / `cached_gather` compute dispatches from `8x2` (`20x45` grid) to **`8x8` (`20x12` grid)**, guarded by `maxTotalThreadsPerThreadgroup >= 64` (zero shader-cache change):
  - Normalized pass cost stepped **`1.835x` (`8x2`) -> `1.458x` (`8x4`) -> `1.297x` (`8x8`)** (**`-29.3%` pass cost**, **`1.130 -> 0.836 ms/frame`**), with `0` GPU errors, `0` hitches, and `0` skipped draws.

---

## 3. Indirect-Dispatch Barrier Ladders, Encoder Retention & Indirect Hoisting

*(Losslessly migrated from `tbdr-pass-fusion.md` Sections 3 & 7.)*

### Apple7 / Apple8 Indirect-Dispatch Barrier Ladder (`WinMac #158`, `32` Producers / `288` Indirect Dispatches)

| Mode | Policy | M1 Max (`Apple7`) | M2 Pro (`Apple8`) |
| :--- | :--- | :---: | :---: |
| Mode 1 | Direct dispatch | `325.6 us` | `136 us` |
| Mode 2 | Fence on pipeline switch | `7,480.4 us` | `6,057 - 7,046 us` |
| **Mode 3** | **Fence only after explicit barriers** | **`839.9 us` (`-88.8%`)** | **`441 us` (`-93%`)** |

### Encoder Retention, Indirect Hoisting & Zero-Size Indirect Compute Storm
- **`KhronosGroup/MoltenVK #2893` (open proposal, `nivogli/MoltenVK@enshrouded-v19`):** Compute encoder retention + concurrent dispatch delivers **`+33%`** on M5 Pro 20c macOS 27.2 (**`27.5 -> 36.6 FPS`**; retention alone `+2.8%`). On M1 Max 24c macOS 27.0: **`21.56 -> 20.71 ms`**, GPU idle **`2.08 -> 1.26 ms` (`-39.4%`)**, compute encoders **`48 -> 9`**. On M4 Pro: **`1,073 -> 701`**.
- **`KhronosGroup/MoltenVK #2841` (split PRs `#2897` `f2594b14` & `#2898` `d8572b73`):** `#2897` lifted **`10.97 -> 23.40 FPS`** and `#2898` reached **`30.2-33.7 FPS`** (**`+~1.2 GB` VRAM caveat**). M2 Max saved `~10 ms` via hoist; M5 Pro adaptive cap lifted **`+38-47%`** (hoist alone `+1.9%`).
- **`dttdrv/mullion` Occupancy Batching & Lock-Pipeline Cap (`mac_verified_adjacent`):** `v0.5-alpha.2` (`a83f669`) occupancy-aware dispatch batching cut splits **`45 -> 6`** (**`0.90 -> 0.18 ms/pass`**, `32 -> 36 FPS`, `-3.47 ms`). `#437`: 4,096-thread lock-pipeline caps M1 Max at `~50%` GPU.
- **Zero-Size Indirect Compute Storm (`srt54558 #389`, M4 Max 128 GB, 240s, `0.3 ms` spread):** Profiles `~34 ms` GPU (`~20 ms` compute across `~1,450` dispatches; `950/1,300` indirect dispatches zero-size at encode and completion; `~680` serial steps + `500-600` barriers), proving translator tweaks yield `<= 0.5 ms` while beta `1138797` raised `> 100 ms` pan hitches `14-20 -> 48-56` (`bn-shared-indirect-compute-zero-size`).
- **Bit-Extracted `RGB9E5` Packing (`WinMac #164`, `WINMAC_METAL_FAST_RGB9E5=1`):** Replaces `log2`/`exp2` with IEEE-754 bit extraction, cutting `1080p` MetalFX finish pass **`161.85 -> 107.79 us` (`-33.4%`, `-54 us`, `0/2,073,600` mismatched pixels** on M1 Max Apple7):
  ```metal
  static inline uint pack_rgb9e5_fast(float3 rgb) {
    float3 c = clamp(rgb, 0.0f, 65408.0f);
    float m = max(max(c.r, c.g), max(c.b, 1.5258789e-5f));
    uint exp_bits = ((as_type<uint>(m) + 0x00004000u) >> 23) - 112u;
    float scale = as_type<float>((142u - exp_bits) << 23);
    uint3 q = uint3(round(c * scale));
    return (exp_bits << 27) | (q.b << 18) | (q.g << 9) | q.r;
  }
  ```

---

## 4. GPU-Counted ICBs (`149.5x`), `Apple7`/`Apple8` Mesh Fusion & Fanless Air Negative Win

*(Losslessly migrated from `tbdr-pass-fusion.md` Sections 3, 7, 8 & 9.)*

### GPU-Counted Indirect Execution Range (`dttdrv/mullion #818`, `149.5x`, `mac_verified_adjacent`)
- **M5 Pro macOS 27.3:** Replacing CPU-bounded indirect draw loops with a GPU-populated **`MTLIndirectCommandBufferExecutionRange`** cut indirect dispatch overhead **`10.91 -> 0.073 ms` (`149.5x`)**, lifting GravityMark **`12.9 -> 79.8 FPS`**.
- **Metal 4 Shader Validation Trap:** Metal 4 shader validation can silently drop GPU-written indirect execution-range reads; run shader validation sweeps on **Metal 3** before benchmarking Metal 4 GPU-counted indirect execution.
- **Five ICB Traps (`apple_docs` + `Mullion #633`):**
  1. Per-CB `MTLResidencySet` (`<= 32/CB`, never queue-attached).
  2. `supportIndirectCommandBuffers = YES` on PSOs; `DrawMeshThreadgroups` (`1<<7`) / `DrawMeshThreads` (`1<<8`) require **`Apple9+`** (indexed/compute ICBs work on `Apple7-11`).
  3. Only **`Apple10+`** supports ICB raster/depth-stencil state changes.
  4. Keep `1-2` root argument pointers; Metal 4 `executeCommands` requires `Dispatch -> Vertex | Object | Mesh` queue barriers.
  5. `Mullion #633` (GravityMark M1): observed **`~4,032 MB`** live ICB cap (`672 B` `inheritBuffers=true` / `800 B` `false` -> `nil` poisoning; NOT an official Apple spec constant).
- **Verified Negative Win (`Hayt #152`, `mac_verified` Dead End):** GPU compute ICB compaction was **dropped after a negative warm ABBA on a fanless 16 GB Apple10 MacBook Air**: extra compute-compaction power degrades sustained thermal equilibrium (`P_sustained <= P_thermal`) more than burst draw-submission savings recover. Gate GPU ICB compaction strictly on active-cooled / measured ABBA wins; never default on fanless 16 GB Airs.
- **Frontier Hypothesis (`B-316-02`, `TIER-B`, `hypothesis`): GPU Stream-Compacted Dense ICB (`Apple9+`):** Combine compute prefix-sum stream compaction with GPU-counted `MTLIndirectCommandBufferExecutionRange` (`Mullion #818`) to strip zero-size/culled draws into a contiguous dense ICB; validate via 60-min `FG=0` ABBA on `Apple9+` with Metal 3 validation parity.

### `Apple7` / `Apple8` Mesh-Draw Fusion, Compute Pull & Micro-Passes
- **Official Mesh Cutoff (`apple_docs`, Feature Set Tables Oct 23, 2026):** Native indirect mesh draw arguments and mesh ICBs start strictly at **`Apple9+`** (`M3-M6`); `Apple7`/`Apple8` (`M1`/`M2`) cap at `1,024` TGs/mesh grid and pay **`~4 us`/empty mesh draw** vs **`< 0.1 us`/vertex draw**.
- **`Apple7`/`Apple8` Mesh-Draw Fusion (`BareMetalVI #1233/#1234`, M1 Max, `mac_verified`):** Merging up to **128 neighboring mesh draws** cut submitted mesh draws **`8,300 -> 1,400`** and reduced total M1 Max GPU frame time **`-17% to -18%`**.
- **`ForjaVI #14/#16` M1 Max (`Apple7`) Indirect Findings (`mac_verified`, NOT guaranteed M2-M5):** `4,600` zero-group indirect mesh draws took `19.65 ms` (`~4.27 us/draw`); `VICTORY_MERGE_DRAWS=1` (`+11-13%` FPS, up to 128 draws/call); `VICTORY_METAL_CLAMP_NO_SPLIT=1` (`~-3 to -6 ms`); `MESH_OBJECT=1` dead end (`~95 -> ~430 ms` render idle); `VICTORY_HALVES_GROUP_SKIP=1` (`-4.5 ms` T0) is a Wave64->Wave32 `execz` compiler pass (`shaders-air-agx.md`), NOT empty-bin compaction.
- **Compute Mesh Pull & Observer Tax (`kettoke/macvan`, M1 Pro 16c ABBA):** `797` vs `639` frames (`+24.7%`, `-18.61 ms/f`, `> 100 ms` gaps `89 -> 37`; **`Apple7`/`Apple8` ONLY**, do NOT force on `Apple9+`). Separate clip extension (`15 -> 39` gaps) from linked (`15 -> 17`). Observer tax: `+2.984/+3.388 ms` per-dispatch timing, `-79.3%` waits = `0` gain, `372/338 px` shared rewrite error; never compare `occupied_union` directly to cycle totals.
- **ZverDVD Pass Notes & Discards:** `17-27 us` compute encoder boundary; `RECT_VERTEX` `-1.7 ms` single A/B (`23.6` vs `19.3` was unmatched `817` vs `1,438` draws/f). Discards: `NOBOUNDS_ALL`, `NOFENCE`, `HEAP_SYNC_PAR_MIN=512`, `PULL_CULL`, `PASS_HOIST`, `PULL_MERGE`, hardcoded `SKIP_DISPATCH` hashes.
- **Warp-Packed Point GS (`dttdrv/mullion #634`, merged):** Packs single-point instanced `POINTLIST` GS across object warp (`M1`: `409,928 -> 13,124` TGs, `71.73 -> 2.44 ms`, `~7.4 -> ~33.6 FPS`). Separate packed instances from dynamic popcount mesh-grid reduction.
- **Finite Sample Grids Are NOT Conservative Rasterization (`BareMetalVI #1240`, `mac_verified` Trap):** Sub-pixel triangles still slip between sample centers on `4x`/`16x`/`64x`/`256x` sample grids.
- **Threadgroup Bilateral, Barnes-Hut & Half-Res `gather()` Wire Resolve (`WinMac #829/#858/#859`, `mac_verified` micro-passes):**
  - Threadgroup-tiled bilateral (`#829`, `2,896 B` TGSM, bit-exact): **`1.46x`** on M3 Pro, **`1.11x`** on M5.
  - Barnes-Hut spatial approximation (`#858`, opt-in approximate): **`2.2x - 2.7x`** at `0.10%` mean / `0.72%` max error.
  - Half-res `2x2` `gather()` steady wire resolve (`#859`): **`0.283 -> 0.026 ms` (`10.97x`)**.
