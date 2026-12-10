---
name: local-eda-mcp
description: >-
  Closed-loop local FPGA development workflow driving locally installed
  ModelSim/Questa, AMD/Xilinx Vivado, and Lattice Diamond via the bundled
  fpga-verilog2001-eda MCP server. Use whenever compiling, linting, simulating,
  synthesizing, placing/routing, generating bitstreams, or triaging timing and
  utilization reports on local EDA tools.
---

# Local 3-Engine EDA MCP Workflow (ModelSim / Vivado / Diamond)

The `fpga-verilog2001` plugin bundles the portable **`fpga-verilog2001-eda`** MCP server (pure Python 3 stdlib, zero external dependencies). On first run, it automatically detects local **ModelSim/Questa**, **AMD/Xilinx Vivado**, and **Lattice Diamond** installations (from environment variables, `PATH`, common install directories, and Windows Start Menu shortcuts) and caches the resolved paths in `${PLUGIN_DATA}/eda_config.json`.

## 1. Recommended Closed-Loop Verification & Build Order

Always follow a fast-feedback closed loop instead of jumping straight to slow Place & Route:

1. **Preflight (once per session)**: Call `eda_toolchain_info` (pass `rescan: true` after installing/upgrading local EDA software) to inspect detected versions, executable paths, licenses, and available Lattice simulation libraries.
2. **Fast Strict Verilog-2001 Lint (~1–2 s)**: Call `modelsim_lint` (`strict_2001: true` uses `vlog -vlog01compat -lint`).
   - Fix **every** syntax error, undeclared wire, width warning, or SV construct before running simulation or synthesis!
3. **Functional Simulation (~3–15 s)**:
   - Call `modelsim_sim` for fast batch simulation (pass `vendor_sim_lib: "ecp3" | "ecp5u" | "machxo2" | "machxo3l" | "xilinx_glbl"` when simulating vendor primitives; set `gui: true` only when the user wants to inspect waveforms in ModelSim GUI).
   - Or call `vivado_xsim` (`use_glbl: true` for Xilinx `UNISIM`/`XPM` primitives) when verifying AMD/Zynq IP natively in Vivado.
4. **Synthesis & Implementation**:
   - **AMD / Zynq (Vivado)**:
     - Use `vivado_quick_flow` (`stage: "synth"` first, then `"impl"` or `"bitstream"`) for clean Non-Project builds from `.v` + `.xdc`.
     - Use `vivado_run_tcl` for existing `.xpr` projects, Zynq Block Designs (`.bd`), IP generation, or exporting hardware platforms (`.hdf` for Vivado 2017.x–2019.1 SDK, `.xsa` for Vivado 2019.2+ Vitis).
   - **Lattice Diamond (ECP3 / ECP5 / MachXO2/3)**:
     - Use `diamond_build` (`stage: "synthesis"` first, then `"map"` -> `"par"` -> `"bitgen"`). Always use `synthesis_tool: "synplify"` for **ECP3**.
     - Use `diamond_run_tcl` for custom `.ldf` project scripting via `pnmainc` / `diamondc`.
5. **Report Triage & Timing Closure**:
   - Inspect structured JSON returned by the MCP tools or re-parse existing build artifacts with `eda_parse_reports`.

## 2. Synthesis & Timing Triage Checklist

When a build fails or misses timing (`WNS < 0`, `par_timing_score > 0`, or `trace_timing_errors > 0`):
1. **Latch / Multi-driver / Pruned Logic First**: Check `latch_warnings` (`SYNTH 8-327` in Vivado, `@W: CL117/CL118` in Synplify Pro) and unexpected 0-LUT optimization (missing clock/reset or disconnected top-level output).
2. **Resource Explosion Check**: If LUT count unexpectedly spikes while BRAM/EBR = 0 or DSP = 0, verify memory arrays have **no reset** and DSP multipliers have input/output pipeline registers.
3. **Timing Closure Order**:
   - First verify constraints are sane (no missing clock period, no false single-cycle constraint across asynchronous clocks).
   - Inspect top failing paths: count logic levels (`LUT` depth). If > 6–8 levels at 100–200 MHz, insert pipeline registers, reduce high fanout, or register module boundaries before tweaking tool strategies.
4. **Never Flood Context**: Rely on MCP JSON summaries first; only read specific lines of `.srr`, `.mrp`, `.twr`, or `vivado_batch.log` around flagged errors/paths.
