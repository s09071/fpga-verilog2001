---
name: rtl-engineering-cdc
description: >-
  RTL engineering workflows for strict Verilog-2001 FPGA designs: clean FSM
  design and Mermaid state-diagram visualization, Clock Domain Crossing (CDC)
  synchronizer patterns (2-FF, pulse sync, handshake, Gray async FIFO, reset
  bridge), auto-instantiation & port alignment templates, and comprehensive
  Verilog-2001 lint/synthesis review checklists. Use when designing FSMs,
  solving CDC issues, instantiating modules, or auditing RTL quality.
---

# RTL Engineering, FSM, CDC & Lint Skill (Verilog-2001)

Use this skill for high-reliability Verilog-2001 RTL architecture, Clock Domain Crossing (CDC) design, FSM implementation/visualization, clean module instantiation, and pre-synthesis lint checks.

## 1. Strict Verilog-2001 Constant `clog2` Helper

Because `$clog2` was added in IEEE 1364-2005 (NOT Verilog-2001), older Synplify Pro (ECP3) or strict `-g2001` flows can reject it. Use this synthesizable Verilog-2001 constant function inside modules that compute address/counter widths from parameters:

```verilog
function integer clog2;
    input integer value;
    integer v;
    begin
        v = value - 1;
        for (clog2 = 0; v > 0; clog2 = clog2 + 1) begin
            v = v >> 1;
        end
    end
endfunction
```
*(Note: for `value <= 1`, guard the width with `(DEPTH <= 1) ? 1 : clog2(DEPTH)`.)*

## 2. Clean Verilog-2001 FSM Architecture & Visualization

### Coding Guidelines
- Encode states with `localparam` (e.g., Binary, Gray, or One-Hot depending on target Fmax & vendor; both Vivado and Synplify Pro automatically optimize FSM encoding when clean case structures are used).
- Use a **3-segment FSM** (recommended for timing closure because outputs are cleanly registered) or **2-segment FSM** (when zero-cycle combinational output is strictly required):
  1. Sequential state register (`state <= next_state;`).
  2. Combinational next-state logic (`always @(*)` with `next_state = state;` default at the very top, plus `default: next_state = S_IDLE;` for fault recovery).
  3. Registered output logic (`always @(posedge clk ...)` driven from `next_state` or `state`).
- Whenever designing or refactoring a non-trivial FSM (≥ 4 states), generate a **Mermaid `stateDiagram-v2`** diagram so the user can visually audit every state transition, reset entry, and error recovery edge!

### Simulation-Only ASCII State Name Helper (Waveform Readability)
```verilog
// synthesis translate_off
reg [8*12-1:0] dbg_state_name;
always @(*) begin
    case (state)
        S_IDLE: dbg_state_name = "S_IDLE";
        S_RUN : dbg_state_name = "S_RUN";
        S_DONE: dbg_state_name = "S_DONE";
        default: dbg_state_name = "S_UNKNOWN";
    endcase
end
// synthesis translate_on
```

## 3. Safe Clock Domain Crossing (CDC) Patterns (Portable AMD + Lattice)

Choose the exact synchronizer matching the signal semantics — **NEVER** pass a raw multi-bit binary counter or combinational glitch directly into a 2-FF synchronizer!

| Signal Type | Safe CDC Pattern | Mandatory Companion Constraint |
| :--- | :--- | :--- |
| **Single-bit slow level** (stable ≥ 1.5–2 dst cycles) | Register in src domain -> 2-FF (or 3-FF for >250 MHz) sync in dst domain | `ASYNC_REG` (Vivado) / `syn_preserve` (Lattice) + `set_false_path -to [1st FF D]` |
| **Single-bit pulse (fast -> slow or slow -> fast)** | **Toggle-synchronizer** (or closed-loop **Req/Ack pulse handshake** when back-to-back pulses may arrive) | `ASYNC_REG` / `syn_preserve` + scoped false path on toggle bit |
| **Multi-bit slow/infrequent bus** (config registers, status) | **Req/Ack 4-phase handshake** (freeze src data register while `req ^ ack_sync` is active; capture in dst only after synced `req` rises) | `set_max_delay -datapath_only` on data bus <= dst clock period (or `MAXDELAY DATAPATH_ONLY` in LPF) |
| **Multi-bit continuous stream** | **Gray-coded Asynchronous FIFO** (depth = power of 2; register binary -> Gray in src domain BEFORE crossing!) | `set_max_delay -datapath_only` on Gray pointers <= `min(T_wr, T_rd)` |
| **External async reset / PLL `LOCK`** | **Reset Bridge** (async assert, 2-FF sync deassert per clock domain) | False path to async `CLR`/`PRE` pins of the reset synchronizer FFs |

### Portable 2-FF Synchronizer (AMD + Lattice Attributes)
```verilog
module cdc_bit_sync #(
    parameter INIT_VAL = 1'b0
) (
    input  wire dst_clk,
    input  wire dst_rst_n,
    input  wire src_sig_reg, // MUST come directly from a register in src_clk domain!
    output wire dst_sig
);
    /* synthesis syn_keep = 1 syn_preserve = 1 */
    (* ASYNC_REG = "TRUE", KEEP = "TRUE" *)
    reg [1:0] sync_ff;

    always @(posedge dst_clk or negedge dst_rst_n) begin
        if (!dst_rst_n) begin
            sync_ff <= {2{INIT_VAL}};
        end else begin
            sync_ff <= {sync_ff[0], src_sig_reg};
        end
    end

    assign dst_sig = sync_ff[1];
endmodule
```

### Portable Reset Synchronizer (Async Assert, Sync Deassert)
```verilog
module reset_sync #(
    parameter STAGES = 2
) (
    input  wire clk,
    input  wire async_rst_n_in, // e.g., ext_rst_n & pll_locked
    output wire sync_rst_n_out
);
    /* synthesis syn_keep = 1 syn_preserve = 1 */
    (* ASYNC_REG = "TRUE", KEEP = "TRUE" *)
    reg [STAGES-1:0] rst_ff;

    always @(posedge clk or negedge async_rst_n_in) begin
        if (!async_rst_n_in) begin
            rst_ff <= {STAGES{1'b0}};
        end else begin
            rst_ff <= {rst_ff[STAGES-2:0], 1'b1};
        end
    end

    assign sync_rst_n_out = rst_ff[STAGES-1];
endmodule
```

## 4. Clean Module Instantiation & Port Alignment Workflow

When asked to instantiate a Verilog module or refactor wrapper wiring:
1. Read the target module's full parameter list and port list carefully (never guess port widths or polarities).
2. Always use **explicit named port connections** (`.port_name (signal_name)`) — never positional connections and never SV `.*`.
3. Align `.port_name` and `(signal_name)` columns neatly, and group ports by function (`Clocks & Resets`, `Control / Config`, `Input Stream`, `Output Stream`, `Status / IRQ`).
4. Declare connecting `wire` signals with exact matching widths right above the instantiation (no implicit 1-bit wire inference!).
5. Flag any unconnected inputs (tie to explicit sized constants like `1'b0`, `{W{1'b0}}`) and explicitly comment intentionally unused outputs (`.unused_port (/* unused */)`).

## 5. Pre-Synthesis Verilog-2001 Lint & Quality Checklist

Before delivering or signing off RTL, audit every file against this list:
1. **Verilog-2001 purity**: Zero SV keywords (`logic`, `always_ff`, `always_comb`, `enum`, `typedef`, `.*`, `'0`, `+=`, `$clog2`).
2. **No unintended latches**: Every combinational `always @(*)` assigns default values to ALL LHS signals at the top and has a `default:` branch in every `case`.
3. **Assignment hygiene**: Only `<=` in sequential `always @(posedge ...)` blocks; only `=` in combinational `always @(*)` blocks.
4. **No multi-driven nets**: Each `reg` is assigned in only ONE `always` block; each `wire` has only ONE continuous driver.
5. **Width & signedness safety**: No unsized integers (`0`, `1`) in concatenations; no silent truncation; no mixed signed/unsigned expressions without explicit `$signed()`/`$unsigned()`.
6. **Reset consistency**: Every flip-flop that must initialize deterministically is reset properly; inferred BRAM/EBR arrays have NO reset; DSP pipeline FFs use synchronous reset only.
7. **CDC completeness**: Zero unsynchronized cross-clock signals, zero combinational logic before a synchronizer's 1st FF, zero multi-bit signals routed through raw 2-FF synchronizers.
8. **Timing friendliness**: No deep combinational loops, no gated fabric clocks (`assign gclk = clk & en;` -> use clock enable `if (en)` or `BUFGCE`/`DCCA` instead!), registered module boundaries on high-speed datapaths.
