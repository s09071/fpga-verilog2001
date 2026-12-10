---
name: lattice-diamond-ecp
description: >-
  Lattice Diamond FPGA development guide for strict Verilog-2001 designs
  targeting ECP3, ECP5, and MachXO2/MachXO3 devices. Use when writing or
  reviewing LPF physical/timing preferences, LDC/FDC synthesis constraints,
  Synplify Pro vs Lattice LSE attributes, EBR/DSP/PLL/DDR primitives, or
  Lattice Diamond Tcl automation scripts.
---

# Lattice Diamond Development Skill (ECP3 / ECP5 / MachXO, Verilog-2001)

Use this skill when developing, reviewing, or constraining Verilog-2001 RTL for Lattice Diamond devices — especially **LatticeECP3**, **ECP5 / ECP5-5G**, and **MachXO2 / MachXO3**.

## 1. Confirm Target Family & Synthesis Engine

Always verify these two details before writing primitives, attributes, or constraints:
1. **Device Family**:
   - **ECP3** (e.g., `LFE3-35EA`, `LFE3-70EA`, `LFE3-150EA`)
   - **ECP5 / ECP5-5G** (e.g., `LFE5U-25F`, `LFE5U-45F`, `LFE5UM5G-85F`)
   - **MachXO2 / MachXO3** (e.g., `LCMXO2-7000HE`, `LCMXO3LF-6900C`)
2. **Synthesis Tool in Lattice Diamond**:
   - **Synplify Pro** (default & mandatory for many ECP3 flows; reads `.fdc` / `.sdc` synthesis timing constraints; classic `/* synthesis ... */` or `(* ... *)` attributes).
   - **Lattice LSE** (common for ECP5 and MachXO2/3; reads `.ldc` synthesis timing constraints).
   - **Place & Route (MAP/PAR/TRACE)** always reads the **`.lpf`** (Lattice Preference File)!

## 2. Critical ECP3 / ECP5 / MachXO Architecture Guardrails

- **Never mix primitives across ECP3, ECP5, and MachXO** — they share similar names (`EHXPLL*`, `DP16K*`, `MULT18X18*`, `IDDRX*`) with incompatible ports and parameters! Always consult [references/ecp3-vs-ecp5-reference.md](./references/ecp3-vs-ecp5-reference.md).
- **Strict Verilog-2001 compatibility for ECP3 + Synplify Pro**:
  - Avoid `$clog2` (not in IEEE 1364-2001); use a local constant `function integer clog2`.
  - Avoid SV syntax completely (`logic`, `always_ff`, `always_comb`, `enum`, `.*`).
- **sysMEM EBR (Block RAM) Inference**:
  - Do **NOT** reset the memory array (`reg [W-1:0] mem [0:D-1]`).
  - Register read address or output data (`q <= mem[addr];`) to infer `DP16KC` (ECP3) / `DP16KD` (ECP5) / `DP8KC` (MachXO2/3).
  - Add an output pipeline register (`REGMODE = OUTREG`) for timing closure on ECP3/ECP5.
  - Use `/* synthesis syn_ramstyle = "block_ram" */` (Synplify) or `(* syn_ramstyle = "block_ram" *)` to control EBR vs PFU/distributed RAM mapping.
- **sysDSP Inference**:
  - Pipeline multiplier inputs, multiplier output, and accumulator output (2–3 stages) with **synchronous** reset so Synplify/LSE packs registers inside `MULT18X18C`/`ALU54A` (ECP3) or `MULT18X18D`/`ALU54B` (ECP5).
- **GSR (Global Set/Reset) & Reset Discipline**:
  - Lattice devices have a dedicated global GSR net driven at configuration release. Keep reset polarity consistent across a module and avoid unnecessary async resets on large data-path arrays/memories/DSP pipelines.
  - Synchronize external async resets and PLL `LOCK` into each clock domain (async assert, sync deassert).
- **Preserving Synchronizers & Debug Nets**:
  - In Synplify Pro / LSE, mark 2-FF CDC synchronizers with `/* synthesis syn_preserve=1 syn_keep=1 */` (and `syn_srlstyle="registers"` if needed) so synthesis does not merge or absorb synchronizer stages into shift registers or retiming!
  - In `.lpf`, constrain CDC paths carefully (see [references/lpf-ldc-constraints.md](./references/lpf-ldc-constraints.md)).

## 3. Reference Guides

- **Primitives & Family Differences (ECP3 vs ECP5 vs MachXO)**: Read [references/ecp3-vs-ecp5-reference.md](./references/ecp3-vs-ecp5-reference.md).
- **LPF / LDC / FDC Constraints & Diamond Tcl Automation**: Read [references/lpf-ldc-constraints.md](./references/lpf-ldc-constraints.md).

## 4. Verification Checklist Before Finishing Lattice Diamond Work

1. Confirm primitive names and port maps match the exact device family (**ECP3** vs **ECP5** vs **MachXO2/3**).
2. Confirm synthesis constraints (`.fdc` for Synplify Pro or `.ldc` for LSE) match implementation constraints (`.lpf`) — avoid conflicting clock periods between synthesis and MAP/PAR!
3. Inspect the **TRACE (`.twr`)** report for setup/hold errors, unconstrained paths, and preference coverage (`Preferences cover ...`).
4. Inspect the **MAP (`.mrp`)** report for unexpected LUT explosion (EBR failed to infer), latch warnings, or unrouted/primary clock resource warnings (`USE PRIMARY NET`).
