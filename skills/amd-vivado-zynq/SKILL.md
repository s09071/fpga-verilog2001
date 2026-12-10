---
name: amd-vivado-zynq
description: >-
  AMD (Xilinx) Vivado and Zynq FPGA development guide for strict Verilog-2001
  designs (7-Series, UltraScale/UltraScale+, Zynq-7000, Zynq UltraScale+ MPSoC).
  Use when writing or reviewing XDC timing/physical constraints, Vivado Tcl
  batch/non-project scripts, BRAM/DSP/XPM inference, or Zynq PS-PL AXI4/AXI4-Lite/
  AXI4-Stream, EMIO, IRQ, and Block Design integrations.
---

# AMD (Xilinx) Vivado & Zynq Development Skill (Verilog-2001)

Use this skill for AMD/Xilinx FPGA engineering workflows in Vivado (including 7-Series, UltraScale/UltraScale+, Zynq-7000, and Zynq UltraScale+ MPSoC).

## 1. Confirm Target Architecture & Flow

Before generating constraints, primitives, or Tcl scripts, check or confirm:
- **Device family & part**: e.g., Zynq-7000 (`xc7z020clg400-2`), Artix-7/Kintex-7, or Zynq UltraScale+ (`xczu3eg-...`).
- **Vivado flow**: GUI Project mode (`.xpr`), scripted Project mode, or Non-Project batch mode (`read_verilog` -> `synth_design` -> `opt_design` -> `place_design` -> `route_design`).
- **Reset & clock topology**: Active-high sync reset vs Zynq PS active-low `FCLK_RESET0_N` / AXI `aresetn`.

## 2. Verilog-2001 Synthesis & Resource Inference Rules (Vivado)

### Block RAM (BRAM) Inference
- **Never** add an asynchronous or synchronous reset to the memory array itself (`reg [W-1:0] mem [0:D-1]`); resetting the array forces LUT/FF synthesis.
- Register the read address or read output (`dout <= mem[raddr];`) to infer `RAMB18E1` / `RAMB36E1` (7-Series) or `RAMB18E2` / `RAMB36E2` (UltraScale+).
- Add an extra output pipeline register (`DOA_REG = 1` / `DOB_REG = 1` equivalent) for high Fmax (> 200 MHz on 7-Series, > 350 MHz on US+).
- Use `(* ram_style = "block" *)` or `(* ram_style = "distributed" *)` (or `"ultra"` on US+) when you need deterministic mapping.

### DSP48E1 / DSP48E2 Inference
- Keep operands explicitly `signed` where needed and pipeline **both inputs (A/B) and outputs (M/P)** by 2–3 stages so Vivado packs AREG/BREG/MREG/PREG into a single `DSP48E1` (25x18 on 7-Series) or `DSP48E2` (27x18 on US+).
- Use **synchronous** resets only on DSP pipeline registers (DSP48 internal flip-flops do NOT have asynchronous resets!).
- Use `(* use_dsp = "yes" *)` when forcing DSP mapping.

### Xilinx Parameterized Macros (XPM)
For Vivado-only modules (where Lattice portability is not needed), prefer `xpm_cdc_*` and `xpm_fifo_*` because Vivado automatically injects scoped XDC constraints for them:
- `xpm_cdc_single`: single-bit level synchronizer (`ASYNC_REG` + scoped false path).
- `xpm_cdc_pulse` / `xpm_cdc_handshake`: pulse / multi-bit bus CDC.
- `xpm_cdc_async_rst` / `xpm_cdc_sync_rst`: safe reset bridge into a PL clock domain.
- `xpm_fifo_async` / `xpm_fifo_sync`: reliable BRAM/distributed FIFO with programmable flags.

> If the module must also compile on **Lattice Diamond**, do NOT instantiate `xpm_*` directly inside core RTL; put `xpm_*` in a vendor wrapper or use portable pure Verilog-2001 CDC/FIFO RTL.

### Useful Vivado Synthesis Attributes (Verilog-2001 Syntax)
```verilog
(* ASYNC_REG = "TRUE" *) reg [1:0] sync_ff;
(* MARK_DEBUG = "TRUE" *) wire [31:0] dbg_bus;
(* KEEP = "TRUE" *)       wire       obs_sig;
(* DONT_TOUCH = "TRUE" *) wire       keep_net;
(* MAX_FANOUT = 32 *)     reg        hi_fanout_reg;
```

## 3. XDC Constraints & Vivado Tcl Workflows

Consult [references/xdc-and-tcl-cheatsheet.md](./references/xdc-and-tcl-cheatsheet.md) when writing or auditing:
- Primary/generated clocks (`create_clock`, `create_generated_clock`) and clock groups (`set_clock_groups -asynchronous`).
- Safe CDC constraints (`set_max_delay -datapath_only` instead of blanket `set_false_path` on Gray-coded buses/handshakes!).
- Source-synchronous I/O constraints (`set_input_delay`, `set_output_delay`), `PACKAGE_PIN` / `IOSTANDARD`, `BITSTREAM.*` settings.
- Non-Project / Project Tcl build scripts, `report_timing_summary`, `report_cdc`, `report_methodology`, and `report_utilization`.

## 4. Zynq-7000 & Zynq UltraScale+ PS-PL Integration

Consult [references/zynq-ps-pl-guide.md](./references/zynq-ps-pl-guide.md) when designing PL IP or Block Design glue for Zynq:
- Choosing the right PS-PL port (**GP / HPM** for control registers vs **HP / HPC** for DMA streaming vs **ACP** for cache-coherent transfers).
- Reset synchronization from `FCLK_RESET0_N` / `pl_resetn0` via `proc_sys_reset` (`peripheral_aresetn`).
- Strict Verilog-2001 **AXI4-Lite slave** register interface and **AXI4-Stream** (`TVALID`/`TREADY`/`TLAST`/`TDATA`) protocol rules.
- EMIO GPIO/SPI/UART/I2C routing, PL-to-PS IRQ (`IRQ_F2P` / `pl_ps_irq0`) edge vs level discipline, and exporting `.xsa` for Vitis/PetaLinux.

## 5. Verification Checklist Before Finishing Vivado Work

1. Run `xvlog -work work <files>` (or Vivado synth) to confirm zero syntax errors in strict Verilog-2001.
2. Check `report_clock_interaction` and `report_cdc` — every red/unsafe crossing must have an explicit synchronizer + constraint.
3. Check `report_methodology` for `TIMING-*`, `SYNTH-*` (especially latch warnings `SYNTH-8-327`), and `LUTAR-*` (async reset comb glitches).
4. Verify `WNS >= 0`, `TNS == 0`, `WHS >= 0`, `THS == 0`, and `WPWS >= 0` in post-route `report_timing_summary`.
