# Xilinx Zynq-7000 & Zynq UltraScale+ PS-PL Integration Guide (Verilog-2001)

## 1. PS-PL Interface Selection Matrix

| Interface | Zynq-7000 Name | Zynq US+ MPSoC Name | Primary Use Case |
| :--- | :--- | :--- | :--- |
| PS Master -> PL Slave (Control) | `M_AXI_GP0/1` (32-bit AXI3) | `M_AXI_HPM0/1_FPD`, `M_AXI_HPM0_LPD` (AXI4) | CPU reading/writing PL control & status registers (via AXI-Lite converter/SmartConnect) |
| PL Master -> PS DDR (High BW) | `S_AXI_HP0..3` (32/64-bit AXI3) | `S_AXI_HP0..3_FPD` (AXI4) | High-throughput DMA, video/ADC/Ethernet streaming directly to/from DDR (non-coherent; software must flush/invalidate D-cache) |
| PL Master -> PS Cache Coherent | `S_AXI_ACP` (64-bit) | `S_AXI_HPC0/1_FPD` / `S_AXI_ACP_FPD` | Low-latency cache-coherent DMA without manual cache maintenance (mind CCI/SCU bandwidth & AxCACHE/AxPROT settings!) |
| Low-Speed Peripherals | `EMIO` (GPIO, SPI, I2C, UART, CAN) | `EMIO` | Routing PS hard peripherals to PL pins or internal PL fabric |
| Interrupts | `IRQ_F2P[15:0]` | `pl_ps_irq0[7:0]`, `pl_ps_irq1[7:0]` | PL notifying PS ARM GIC (avoid glitches: always drive from a clean registered FF!) |

## 2. Critical Zynq PS-PL Engineering Pitfalls

1. **Reset Synchronizer**:
   - `FCLK_RESET0_N` (Zynq-7000) / `pl_resetn0` (Zynq US+) is asynchronous to PL clocks.
   - Always pass it through `Processor System Reset` (`proc_sys_reset`) in Block Design (synchronized to each `FCLK_CLKx` / MMCM clock) and use `peripheral_aresetn` (for AXI peripherals) or `peripheral_reset` (active-high for custom PL logic).
2. **AXI4-Lite Deadlock Avoidance**:
   - Never gate `AWREADY` with `WVALID` in a circular way, and never wait for `BREADY` before accepting `AW`/`W` unless cleanly handled.
   - Always accept `AW` and `W` independently (or when both are valid without combinational dependency of `*VALID` on `*READY` on the master side).
   - Always respond to **every** unmapped address within your slave's address window with `OKAY` (2'b00) and deterministic read data (e.g., `32'hDEAD_BEEF` or `32'd0`) — hanging an AXI transaction freezes the Zynq CPU!
3. **AXI4-Stream (`TVALID`/`TREADY`) Rules**:
   - Once a master asserts `TVALID`, `TDATA`/`TKEEP`/`TLAST` MUST remain stable until `TVALID && TREADY` is sampled on `posedge aclk`.
   - `TVALID` MUST NEVER depend combinationally on `TREADY`.
   - Always assert `TLAST` cleanly on packet/frame boundaries when feeding `AXI DMA` (`S2MM`), otherwise DMA will stall waiting for end-of-packet.
4. **PS Interrupt (`IRQ_F2P`) Discipline**:
   - Register the interrupt output inside PL before connecting to `IRQ_F2P`.
   - For **level-sensitive** interrupts (recommended for AXI-Lite status registers), assert until software writes a W1C (Write-1-to-Clear) status bit.
   - For **rising-edge** interrupts, ensure pulse width is well above the PS GIC clock period (at least 3–4 PL cycles if PL clock > CPU/GIC peripheral clock, or use handshake/level IRQ).
5. **Verilog-2001 Packaging into Vivado IP Integrator (Block Design)**:
   - Use **Module Reference** (`Add Module` in BD) directly for Verilog-2001 `.v` files (note: BD Module Reference requires top-level `.v` to be Verilog-2001/1995; SV top-level is NOT supported as a direct BD Module Reference without a `.v` wrapper!).
   - Add `(* X_INTERFACE_INFO = ... *)` attributes on Verilog-2001 ports so Vivado BD automatically groups clocks, resets, AXI4-Lite, and AXI4-Stream ports!

## 3. Verilog-2001 Zynq BD Interface Attributes Example

```verilog
module pl_ctrl_reg #(
    parameter C_S_AXI_ADDR_WIDTH = 8,
    parameter C_S_AXI_DATA_WIDTH = 32
) (
    (* X_INTERFACE_INFO = "xilinx.com:signal:clock:1.0 s_axi_aclk CLK" *)
    (* X_INTERFACE_PARAMETER = "ASSOCIATED_BUSIF S_AXI, ASSOCIATED_RESET s_axi_aresetn, FREQ_HZ 100000000" *)
    input  wire                          s_axi_aclk,

    (* X_INTERFACE_INFO = "xilinx.com:signal:reset:1.0 s_axi_aresetn RST" *)
    (* X_INTERFACE_PARAMETER = "POLARITY ACTIVE_LOW" *)
    input  wire                          s_axi_aresetn,

    // AXI4-Lite Write Address
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI AWADDR" *)
    input  wire [C_S_AXI_ADDR_WIDTH-1:0] s_axi_awaddr,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI AWVALID" *)
    input  wire                          s_axi_awvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI AWREADY" *)
    output reg                           s_axi_awready,

    // AXI4-Lite Write Data
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI WDATA" *)
    input  wire [C_S_AXI_DATA_WIDTH-1:0] s_axi_wdata,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI WSTRB" *)
    input  wire [3:0]                    s_axi_wstrb,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI WVALID" *)
    input  wire                          s_axi_wvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI WREADY" *)
    output reg                           s_axi_wready,

    // AXI4-Lite Write Response
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI BRESP" *)
    output wire [1:0]                    s_axi_bresp,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI BVALID" *)
    output reg                           s_axi_bvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI BREADY" *)
    input  wire                          s_axi_bready,

    // AXI4-Lite Read Address / Data
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI ARADDR" *)
    input  wire [C_S_AXI_ADDR_WIDTH-1:0] s_axi_araddr,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI ARVALID" *)
    input  wire                          s_axi_arvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI ARREADY" *)
    output reg                           s_axi_arready,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI RDATA" *)
    output reg  [C_S_AXI_DATA_WIDTH-1:0] s_axi_rdata,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI RRESP" *)
    output wire [1:0]                    s_axi_rresp,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI RVALID" *)
    output reg                           s_axi_rvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:aximm:1.0 S_AXI RREADY" *)
    input  wire                          s_axi_rready
);
    assign s_axi_bresp = 2'b00; // OKAY
    assign s_axi_rresp = 2'b00; // OKAY
    // ... register map implementation ...
endmodule
```
