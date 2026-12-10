# FPGA Verilog-2001 Development Rules (AMD / Zynq & Lattice)

The rules below apply whenever the user is working on FPGA / RTL / Verilog / constraint / simulation / Tcl tasks. Do not force these rules onto unrelated pure-software tasks.

## 1. Strict Verilog-2001 (IEEE 1364-2001) Compliance

All generated or edited RTL and testbench `.v` / `.vh` files MUST strictly conform to **Verilog-2001 (IEEE 1364-2001)** unless the user explicitly asks for SystemVerilog or VHDL.

- **Forbidden SystemVerilog / Verilog-2005+ constructs**:
  - Do NOT use `logic`, `bit`, `byte`, `int`, `shortint`, `longint`, `enum`, `typedef`, `struct`, `union`, `interface`, `package`, `import`.
  - Do NOT use `always_ff`, `always_comb`, `always_latch`, `unique`, `priority`, `final`, `inside`, `do...while`.
  - Do NOT use SV port wildcards (`.*`, `.name`), unsized fill literals (`'0`, `'1`, `'x`, `'z`), or compound assignments (`++`, `--`, `+=`, `-=`).
  - Do NOT use `$clog2` in strict Verilog-2001 code (introduced in IEEE 1364-2005; older Synplify Pro / ECP3 flows or `-g2001` reject it). Instead, include a local constant `function integer clog2;` when log2 width calculation is needed.
  - Do NOT use 2D/unpacked arrays on module ports (not legal in Verilog-2001); flatten buses and slice with indexed part-select (`bus[i*W +: W]`).
- **Required Verilog-2001 style**:
  - Use ANSI-style module headers with explicit `wire`/`reg` and explicit bit widths (`input wire [W-1:0] din`, `output reg [W-1:0] dout`).
  - Use `always @(posedge clk)` (or `always @(posedge clk or negedge rst_n)` when async reset is required) with **non-blocking assignments (`<=`)** for sequential logic.
  - Use `always @(*)` with **blocking assignments (`=`)** and explicit defaults at the top of the block for combinational logic to guarantee zero unintended latches.
  - Never mix blocking and non-blocking assignments in the same `always` block.
  - Use `localparam` for internal constants and FSM states; never use `parameter` for non-overridable internal state encodings.
  - Explicitly match bit widths on literals and arithmetic (`8'd0`, `{1'b0, a} + {1'b0, b}`) to avoid silent truncation and lint warnings.
  - Put `` `default_nettype none `` guard carefully only if matching project convention (always pair with `` `default_nettype wire `` at EOF to avoid breaking vendor IP / simulation libraries).

## 2. Vendor & Architecture Awareness

Before writing primitives, constraints, or synthesis attributes, identify the target device family (ask if unclear):

- **AMD (Xilinx) Vivado / Zynq (7-Series, UltraScale+, Zynq-7000, Zynq US+)**:
  - Prefer **active-high synchronous reset** on 7-Series/UltraScale+ fabric where feasible (lower LUT/control-set overhead); when interfacing with Zynq PS `FCLK_RESET0_N` / AXI `aresetn`, synchronize reset release cleanly into each PL clock domain.
  - Use `(* ASYNC_REG = "TRUE" *)` on synchronizer registers and `(* KEEP = "TRUE" *)` / `(* DONT_TOUCH = "TRUE" *)` only where needed.
  - Prefer AMD XPM macros (`xpm_cdc_*`, `xpm_fifo_*`, `xpm_memory_*`) for Vivado 2016+ projects or portable pure Verilog-2001 RTL when cross-vendor portability with Lattice is required.
- **Lattice Diamond (ECP3, ECP5, MachXO2/XO3)**:
  - Distinguish **ECP3** vs **ECP5** vs **MachXO2/3** primitives strictly — NEVER mix them (e.g., ECP3 uses `EHXPLLF` / `MULT18X18C` / `ALU54A` / `DP16KC` / `IDDRXD1`, while ECP5 uses `EHXPLLL` / `MULT18X18D` / `ALU54B` / `DP16KD` / `IDDRX1F`).
  - Respect **Synplify Pro** vs **Lattice LSE** synthesis attribute differences (`/* synthesis syn_keep=1 */` vs `(* syn_keep = 1 *)`, `.fdc`/`.ldc` vs `.lpf`).
  - Keep reset strategy consistent with Lattice GSR/EBR rules (do NOT add asynchronous reset to inferred Block RAM / EBR memory arrays, or synthesis will fall back to distributed LUTs).

## 3. Hardware Safety & Engineering Discipline

- **Never silently ignore CDC**: Flag every signal crossing clock domains and require an appropriate synchronizer (2-FF/3-FF for single-bit level, toggle/pulse sync, handshake, or Gray-coded async FIFO for multi-bit data) plus matching XDC or LPF/LDC timing constraints.
- **Keep vendor-independent RTL clean**: Separate pure Verilog-2001 core logic from vendor-specific wrappers (PLL, DDR I/O, SERDES, Zynq AXI/BD glue) so logic can be reused across AMD and Lattice projects.
- **Activate bundled skills & local EDA MCP** for detailed procedures:
  - `local-eda-mcp`: Direct closed-loop execution on local ModelSim/Questa, Vivado, and Lattice Diamond via the `fpga-verilog2001-eda` MCP server.
  - `amd-vivado-zynq`: Vivado XDC, Tcl batch scripts, BRAM/DSP/XPM, Zynq PS-PL & AXI integration.
  - `lattice-diamond-ecp`: Lattice Diamond (ECP3 / ECP5 / MachXO) LPF/LDC/FDC, primitives, Synplify/LSE, Tcl flows.
  - `verilog2001-tb-sim`: Verilog-2001 testbenches, self-checking tasks, VCD/FST waveforms, `xsim`/`iverilog`/`Questa`.
  - `rtl-engineering-cdc`: FSM templates + Mermaid state diagrams, CDC patterns, auto-instantiation, Verilog-2001 lint checklist.
