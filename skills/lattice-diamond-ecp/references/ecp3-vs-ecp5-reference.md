# Lattice ECP3 vs ECP5 vs MachXO2/3 Architecture & Primitive Reference

## 1. Primitive Mapping Table (NEVER Mix Across Families!)

| Hardware Block | Lattice ECP3 | Lattice ECP5 / ECP5-5G | MachXO2 / MachXO3 |
| :--- | :--- | :--- | :--- |
| **sysCLOCK PLL** | `EHXPLLF` | `EHXPLLL` | `EHXPLLJ` |
| **Internal Oscillator** | `OSCF` | `OSCG` | `OSCH` |
| **sysMEM EBR (True Dual-Port)** | `DP16KC` (18 Kb) | `DP16KD` (18 Kb) | `DP8KC` (9 Kb) |
| **sysMEM EBR (Pseudo Dual-Port)** | `PDPW16KC` | `PDPW16KD` | `PDPW8KC` |
| **sysDSP Multiplier** | `MULT18X18C` | `MULT18X18D` | *(No dedicated sysDSP)* |
| **sysDSP ALU / Accumulator** | `ALU54A` | `ALU54B` | *(No dedicated sysDSP)* |
| **1:1 DDR Input / Output** | `IDDRXD1` / `ODDRXD1` | `IDDRX1F` / `ODDRX1F` | `IDDRXE` / `ODDRXE` |
| **1:2 / 7:1 High-Speed I/O Gear** | `IDDRX2D`, `IDDRX4B`, `ODDRX2D` | `IDDRX2F`, `IDDR71B`, `ODDRX2F`, `ODDR71B` | `IDDRX2E`, `ODDRX2E` |
| **Clock Mux / Divider / Edge Clk** | `DCS`, `CLKDIVC`, `ECLKSYNCB` | `DCCA`, `DCS`, `CLKDIVF`, `ECLKSYNCB` | `DCCA`, `CLKDIVC`, `ECLKSYNCA` |
| **SERDES / PCS** | `PCSD` (up to 3.2 Gbps) | `DCUA` (up to 3.2 / 5 Gbps on 5G) | *(None)* |
| **Global Reset / Power-Up** | `GSR`, `PUR` | `GSR`, `PUR` | `GSR`, `PUR` |

> **Best Practice**: For complex clocked/SERDES IP (`EHXPLLF`, `EHXPLLL`, `PCSD`, `DCUA`, DDR3 controller), generate the vendor wrapper via **Lattice Diamond Clarity Designer (ECP5)** or **IPexpress (ECP3 / MachXO)**, and keep your core RTL pure Verilog-2001.

## 2. ECP3-Specific Engineering Notes

- **Toolchain & Synthesis**: ECP3 primarily relies on **Synplify Pro** inside Lattice Diamond (check your Diamond license/installation). Keep synthesis attributes compatible with Synplify Pro:
  - `/* synthesis syn_keep=1 */`
  - `/* synthesis syn_preserve=1 */`
  - `/* synthesis syn_ramstyle="block_ram" */` (or `"distributed"`, `"registers"`)
  - `/* synthesis syn_encoding="onehot" */` (or `"sequential"`, `"gray"`)
  - `/* synthesis syn_noprune=1 */` (prevent pruning black-box / debug modules)
- **Clock Tree**: ECP3 has 8 primary clock nets per quadrant (`USE PRIMARY NET` in `.lpf`) plus edge clocks (`ECLK`) for high-speed DDR/LVDS interfaces. Avoid driving logic clocks through general routing; use `DCCA` / PLL outputs.
- **EBR (`DP16KC`)**: 18 Kbit blocks (up to 36-bit width in PDP mode `PDPW16KC`). Supports `NORMAL`, `WRITETHROUGH`, and `READBEFOREWRITE` modes. Adding an output register stage (`OUTREG`) significantly improves Tco and Fmax.
- **sysDSP (`MULT18X18C` + `ALU54A`)**: Two `MULT18X18C` blocks feed one `ALU54A` for MAC / symmetric FIR / complex multiply. Pipeline inputs & outputs to hit 200+ MHz cleanly.

## 3. ECP5-Specific Engineering Notes

- **Synthesis**: Supports both **Lattice LSE** (`.ldc`) and **Synplify Pro** (`.fdc`).
- **Dual-Purpose Config Pins**: Pins like `PROGRAMN`, `INITN`, `CFG0..2`, `JTAG`, and SPI flash clock (`USRMCLK`) require careful `SYSCONFIG` preferences in `.lpf` (e.g., `SYSCONFIG CONFIG_IOVOLTAGE=3.3 MCCLK_FREQ=38.8 MASTER_SPI_PORT=DISABLE;`).
- **PLL (`EHXPLLL`)**: Supports 4 outputs (`CLKOP`, `CLKOS`, `CLKOS2`, `CLKOS3`) with dynamic phase shifting (`PHASESEL`, `PHASEDIR`, `PHASESTEP`). Always gate downstream reset with synchronized `LOCK`.
- **Internal Oscillator (`OSCG`)**: Coarse frequency tolerance (~±15%–20% over PVT) — suitable for configuration/watchdog/boot sequencing, NOT for UART/Ethernet/high-precision baud generation without external crystal!

## 4. Portable Verilog-2001 Simple Dual-Port EBR Inference Template

Works cleanly across **Lattice ECP3 (Synplify Pro)**, **Lattice ECP5 (LSE / Synplify)**, and **AMD Vivado (BRAM)**:

```verilog
module sdp_bram_2001 #(
    parameter DATA_W = 16,
    parameter ADDR_W = 10   // 1024 x 16 = 16 Kbit -> fits 1x DP16KC / DP16KD / RAMB18
) (
    input  wire              wr_clk,
    input  wire              wr_en,
    input  wire [ADDR_W-1:0] wr_addr,
    input  wire [DATA_W-1:0] wr_data,

    input  wire              rd_clk,
    input  wire              rd_en,
    input  wire [ADDR_W-1:0] rd_addr,
    output reg  [DATA_W-1:0] rd_data
);
    localparam DEPTH = (1 << ADDR_W);

    /* synthesis syn_ramstyle = "block_ram" */
    (* ram_style = "block" *)
    reg [DATA_W-1:0] mem [0:DEPTH-1];

    always @(posedge wr_clk) begin
        if (wr_en) begin
            mem[wr_addr] <= wr_data;
        end
    end

    // Registered output (no async reset on mem or rd_data!) for clean EBR/BRAM mapping
    always @(posedge rd_clk) begin
        if (rd_en) begin
            rd_data <= mem[rd_addr];
        end
    end
endmodule
```
