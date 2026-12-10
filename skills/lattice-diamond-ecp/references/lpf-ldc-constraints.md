# Lattice Diamond LPF / LDC / FDC Constraints & Tcl Reference

## 1. LPF (Lattice Preference File — MAP / PAR / TRACE)

Every LPF statement ends with a semicolon `;`. Watch out for case sensitivity and exact net/port names after synthesis!

### System & Global Setup
```lpf
BLOCK RESETPATHS ;
BLOCK ASYNCPATHS ;
BLOCK JTAGPATHS ;

# Example ECP5 / ECP3 Sysconfig (check exact board schematic & voltage!)
# SYSCONFIG MCCLK_FREQ=38.8 CONFIG_IOVOLTAGE=3.3 SLAVE_SPI_PORT=DISABLE MASTER_SPI_PORT=ENABLE ;
```

### Pin Location & I/O Standards
```lpf
LOCATE COMP "sys_clk_i" SITE "A10" ;
IOBUF  PORT "sys_clk_i" IO_TYPE=LVCMOS33 PULLMODE=NONE ;

# Differential pair (assign P-side site; Diamond automatically binds N-side)
LOCATE COMP "lvds_rx_p" SITE "D5" ;
IOBUF  PORT "lvds_rx_p" IO_TYPE=LVDS25 DIFFRESISTOR=100 ;

# Output drive strength & slew rate
LOCATE COMP "spi_sclk_o" SITE "C12" ;
IOBUF  PORT "spi_sclk_o" IO_TYPE=LVCMOS33 DRIVE=8 SLEWRATE=FAST ;
```

### Clocks & Primary Routing
```lpf
# Input port clock frequency
FREQUENCY PORT "sys_clk_i" 50.000000 MHz ;

# Internal PLL output net frequency (confirm exact net name in .mrp / Preference Editor)
FREQUENCY NET "clk_100m" 100.000000 MHz ;
USE PRIMARY NET "clk_100m" ;
USE PRIMARY NET "clk_200m" ;
```

### Safe CDC & Timing Exceptions in LPF
```lpf
# Cross-clock domain isolation (ONLY when proper RTL synchronizers / async FIFOs exist!)
BLOCK PATH FROM CLKNET "clk_a" TO CLKNET "clk_b" ;
BLOCK PATH FROM CLKNET "clk_b" TO CLKNET "clk_a" ;

# Better for Gray-coded FIFO pointers: bound skew with MAXDELAY instead of pure BLOCK PATH!
# (Define cell groups or net groups for the Gray pointer register-to-register crossing)
MAXDELAY FROM CELL "u_fifo/wr_ptr_gray_*" TO CELL "u_fifo/wr_ptr_sync1_*" 8.000 ns DATAPATH_ONLY ;

# Multicycle path example (2-cycle enable path)
MULTICYCLE FROM CELL "u_dsp/src_reg_*" TO CELL "u_dsp/dst_reg_*" 2.000 X ;
```

### I/O Timing Constraints (Source-Synchronous / System-Synchronous)
```lpf
# Input setup/hold relative to clock port
INPUT_SETUP PORT "adc_data_i[*]" 2.500 ns HOLD 1.000 ns CLKPORT "adc_clk_i" ;

# Clock-to-out max delay
CLOCK_TO_OUT PORT "dac_data_o[*]" 6.000 ns CLKPORT "sys_clk_i" ;

# Pack I/O flip-flops into PIC (IOB equivalent)
IOBUF PORT "spi_mosi_o" IO_TYPE=LVCMOS33 ;
USE DIN  CELL "u_spi/miso_ff" ;
USE DOUT CELL "u_spi/mosi_ff" ;
```

## 2. Synthesis Timing Constraints: `.fdc` (Synplify Pro) vs `.ldc` (Lattice LSE)

Both use SDC-like commands during synthesis (BEFORE MAP/PAR sees the `.lpf`):

```tcl
# Synplify Pro (.fdc) or Lattice LSE (.ldc)
create_clock -name {sys_clk} -period 20.000 [get_ports {sys_clk_i}]

# Asynchronous clock groups in synthesis
set_clock_groups -asynchronous \
    -group [get_clocks {clk_100m}] \
    -group [get_clocks {clk_125m}]

# Scoped max_delay for Gray-code CDC pointers
set_max_delay -datapath_only -from [get_cells {*wr_ptr_gray*}] -to [get_cells {*wr_ptr_sync1*}] 8.000
```

> **Trap to avoid**: In Synplify Pro (`.fdc`), syntax uses `{}` or `p:port_name` / `n:net_name` conventions if needed; always check Synplify `.srr` log for `Unmatched object` warnings!

## 3. Lattice Diamond Tcl Batch Script Template (`pnmainc`)

Run headless via Diamond Tcl Console (`pnmainc build_diamond.tcl`):

```tcl
# Open or create Diamond project (.ldf)
# prj_project new -name "my_ecp3_proj" -impl "impl1" -dev LFE3-35EA-8FN484C -synthesis "synplify"
prj_project open "my_ecp3_proj.ldf"

# Optional: add Verilog-2001 sources & LPF
# prj_src add "./rtl/top.v"
# prj_src add "./constraints/top.lpf"

# Run full build flow: Synthesis -> Translate -> Map -> PAR -> Timing -> Bitstream
prj_run Synthesis -impl impl1 -forceOne
prj_run Translate -impl impl1
prj_run Map       -impl impl1
prj_run PAR       -impl impl1
prj_run Export    -impl impl1 -task Bitgen

# Save and close
prj_project save
prj_project close
```

Key report files to inspect inside `impl1/`:
- `*.srr` (Synplify Pro synthesis log — check clock estimation, inferred RAM/DSP, latches, pruned logic)
- `*.mrp` (MAP report — check LUT/EBR/DSP/PLL resource summary & design errors)
- `*.par` (Place & Route report — check routing completion & score = 0)
- `*.twr` (TRACE static timing report — check preference pass/fail and worst-case slack)
