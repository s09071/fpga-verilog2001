---
name: verilog2001-tb-sim
description: >-
  Strict Verilog-2001 testbench architecture, self-checking verification tasks,
  VCD/FST waveform dumping (for Surfer, WaveTrace, GTKWave), and batch
  simulation flows for Vivado xsim, Icarus Verilog (-g2001), ModelSim/Questa,
  and Lattice Active-HDL. Use when writing testbenches, debugging simulation
  failures, or setting up waveform dumps and simulation scripts.
---

# Verilog-2001 Testbench & Simulation Skill

Use this skill whenever creating or reviewing testbenches, simulation scripts, or waveform debugging workflows for AMD Vivado and Lattice Diamond projects.

## 1. Strict Verilog-2001 Testbench Design Principles

Every generated testbench MUST be strict **Verilog-2001 (IEEE 1364-2001)**:
- Always start with `` `timescale 1ns / 1ps ``.
- Avoid SystemVerilog testbench constructs (`logic`, `bit`, `int`, `program`, `class`, `assert`, `final`, `$urandom_range`, `forever` inside `fork..join_none`).
- Use `reg` for driven DUT inputs, `wire` for DUT outputs, `integer` for loop/error counters, and `task` for reusable stimulus/check transactions.
- **Avoid race conditions**: Drive DUT inputs on `negedge clk` or via non-blocking assignments (`<=`) at `posedge clk`; sample DUT outputs on `posedge clk` (or `#1` after `posedge clk`).
- **Always include**:
  1. Deterministic clock generator(s) (`initial clk = 1'b0; always #(CLK_PERIOD/2) clk = ~clk;`).
  2. Clean reset sequence holding reset for multiple clock cycles before stimulus begins.
  3. **Self-checking assertions** (`err_cnt` counter + clear `$display("[PASS] ...")` / `$display("[FAIL] ...")` messages + final pass/fail summary).
  4. **Simulation watchdog timeout** so a hung handshake or FSM never loops forever!
  5. **Waveform dump block** (`$dumpfile` / `$dumpvars`) ready for **Surfer**, **WaveTrace**, or **GTKWave**.

## 2. Standard Self-Checking Verilog-2001 Testbench Template

```verilog
`timescale 1ns / 1ps

module tb_my_module;

    localparam integer CLK_PERIOD = 10; // 100 MHz
    localparam integer DATA_W     = 16;

    reg               clk;
    reg               rst_n;
    reg               in_valid;
    reg  [DATA_W-1:0] in_data;
    wire              out_valid;
    wire [DATA_W-1:0] out_data;

    integer err_cnt;
    integer case_cnt;

    // 1. Clock Generation
    initial begin
        clk = 1'b0;
        forever #(CLK_PERIOD / 2) clk = ~clk;
    end

    // 2. DUT Instantiation (Explicit Named Port Connections)
    my_module #(
        .DATA_W (DATA_W)
    ) u_dut (
        .clk       (clk),
        .rst_n     (rst_n),
        .in_valid  (in_valid),
        .in_data   (in_data),
        .out_valid (out_valid),
        .out_data  (out_data)
    );

    // 3. Waveform Dump (Compatible with Surfer / WaveTrace / GTKWave)
    initial begin
        $dumpfile("tb_my_module.vcd");
        $dumpvars(0, tb_my_module);
    end

    // 4. Simulation Timeout Watchdog
    initial begin
        #(CLK_PERIOD * 50000);
        $display("[TIMEOUT] Simulation exceeded maximum cycle budget at %0t ns", $time);
        $finish;
    end

    // 5. Reusable Tasks
    task apply_reset;
        input integer cycles;
        begin
            rst_n    <= 1'b0;
            in_valid <= 1'b0;
            in_data  <= {DATA_W{1'b0}};
            repeat (cycles) @(posedge clk);
            rst_n    <= 1'b1;
            @(posedge clk);
        end
    endtask

    task check_equal;
        input [DATA_W-1:0] actual;
        input [DATA_W-1:0] expected;
        input [8*32-1:0]   label;
        begin
            case_cnt = case_cnt + 1;
            if (actual !== expected) begin
                $display("[FAIL] %0s @%0t ns: got=0x%0h expected=0x%0h", label, $time, actual, expected);
                err_cnt = err_cnt + 1;
            end
        end
    endtask

    // 6. Test Sequence
    initial begin
        err_cnt  = 0;
        case_cnt = 0;

        apply_reset(5);

        // Directed & edge-case tests (reset values, min/max, back-to-back, stall)
        @(posedge clk);
        in_valid <= 1'b1;
        in_data  <= 16'hA55A;
        @(posedge clk);
        in_valid <= 1'b0;

        // Wait & verify
        @(posedge clk);
        #1;
        check_equal(out_data, 16'hA55A, "basic_transfer");

        repeat (10) @(posedge clk);
        if (err_cnt == 0) begin
            $display("==========================================");
            $display("[PASS] All %0d checks passed!", case_cnt);
            $display("==========================================");
        end else begin
            $display("==========================================");
            $display("[FAIL] %0d / %0d checks FAILED!", err_cnt, case_cnt);
            $display("==========================================");
        end
        $finish;
    end

endmodule
```

## 3. Vendor Primitive Simulation Gotchas

### Lattice ECP3 / ECP5 / MachXO Primitives
When simulating Lattice primitives (`EHXPLLF`, `EHXPLLL`, `DP16KC`, `DP16KD`, `MULT18X18C`, etc.) in Active-HDL, ModelSim, or Questa, instantiate **`GSR`** and **`PUR`** in the top-level testbench (otherwise Lattice simulation models stay stuck in reset / `X`!):
```verilog
// Required when simulating Lattice structural primitives (ECP3 / ECP5 / MachXO)
GSR GSR_INST (.GSR(1'b1));
PUR PUR_INST (.PUR(1'b1));
```

### AMD (Xilinx) Primitives (`UNISIM` / `XPM`)
When simulating Xilinx primitives (`MMCME2_ADV`, `DSP48E1`, `RAMB36E1`, `xpm_*`) in Vivado `xsim` or ModelSim/Questa:
- Include Xilinx `glbl` module during elaboration (drives `GSR` pulse for the first 100 ns — do NOT expect Xilinx primitive outputs to settle until after 100 ns!).

## 4. Batch Simulation Command Reference

### Vivado Simulator (`xsim`) — Windows PowerShell / CMD
```powershell
# Compile (strict Verilog, no SV flag)
xvlog -work work ./rtl/my_module.v ./tb/tb_my_module.v

# Elaborate (add glbl -L unisims_ver -L xpm if using Xilinx primitives/XPM)
xelab -debug typical -top tb_my_module -snapshot sim_snap

# Run headless
xsim sim_snap -R
```
- To dump Vivado `.wdb` waveform for GUI inspection: pass `-tclbatch run_sim.tcl` containing `log_wave -recursive *; run all; quit`.

### Icarus Verilog (`iverilog` — Strict Verilog-2001 Syntax Gate!)
`iverilog -g2001 -Wall` is an excellent fast lint & simulation gate for strict Verilog-2001 compliance:
```powershell
iverilog -g2001 -Wall -o sim.vvp ./rtl/my_module.v ./tb/tb_my_module.v
vvp sim.vvp
# Optional FST output (much smaller & faster for Surfer / GTKWave than VCD):
vvp sim.vvp -fst
```

### ModelSim / Questa / Lattice Active-HDL (`vlog` / `vsim`)
```tcl
vlib work
vlog -vlog01compat -work work ./rtl/my_module.v ./tb/tb_my_module.v
vsim -batch -do "onfinish stop; run -all; quit -f" work.tb_my_module
```
*(Use `-batch` instead of `-c` on ModelSim 10.6d Windows to avoid IPv6 `::1` RPC socket errors. Add `-L ovi_ecp3` / `-y .../cae_library/simulation/verilog/ecp3 +libext+.v` when simulating Lattice ECP3/ECP5 structural primitives.)*

## 5. Waveform Debugging Tips (Surfer / WaveTrace / GTKWave)
- Prefer `.fst` (via `vvp -fst` or `vcd2fst`) for long simulations — typically 10x–50x smaller than `.vcd` and loads instantaneously in **Surfer** or **GTKWave**.
- Group signals logically in the waveform viewer: `clk/rst` -> `FSM state` -> `input handshake (valid/ready/data)` -> `internal counters/flags` -> `output handshake`.
- For Verilog-2001 FSM debugging, optionally add a simulation-only ASCII state name string (`// synthesis translate_off` ... `// synthesis translate_on`) so waveforms display human-readable state names like `"IDLE"`, `"RUN"`, `"DONE"` instead of raw hex codes!
