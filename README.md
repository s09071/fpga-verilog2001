# FPGA Verilog-2001 开发套件 (AMD / Zynq & Lattice)

面向严格 **Verilog-2001 (IEEE 1364-2001)** 的 Antigravity 可移植插件，全面覆盖 **AMD (Xilinx) Vivado / Zynq (7-Series / UltraScale+ / Zynq-7000 / Zynq US+)** 与 **Lattice Diamond (ECP3 / ECP5 / MachXO2/3)**，并内置**零外部依赖、自动探测本机 EDA 路径的三引擎本地 MCP Server**（ModelSim/Questa + Vivado + Lattice Diamond）。

---

## 快速安装（给接收方）

### 前置条件
- 已安装 **Antigravity**（App / CLI / IDE 均可）
- 若需使用本地三引擎 EDA MCP 工具：本机需安装 **Python 3**（且 `python` 命令在系统 `PATH` 中），以及你实际使用的 **ModelSim/Questa**、**AMD Vivado** 或 **Lattice Diamond**（缺哪套不影响另外两套使用；纯 RTL 编写/审查功能零依赖）。

### 安装方式（任选其一）

- **方式 A（Windows 一键脚本）**：解压后在插件目录中右键/终端运行：
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\install.ps1
  ```
- **方式 B（macOS / Linux 一键脚本）**：
  ```bash
  bash ./install.sh
  ```
- **方式 C（手动拷贝）**：将整个 `fpga-verilog2001` 目录复制到：
  - 全局生效：`~/.gemini/config/plugins/fpga-verilog2001/`（Windows 为 `%USERPROFILE%\.gemini\config\plugins\fpga-verilog2001\`）
  - 或仅对单个工程生效：`<工程根目录>\.agents\plugins\fpga-verilog2001\`
- **方式 D（通过 Git / Antigravity CLI 安装）**：
  ```bash
  agy plugin install https://github.com/s09071/fpga-verilog2001
  # 或直接克隆到全局插件目录：
  git clone https://github.com/s09071/fpga-verilog2001.git ~/.gemini/config/plugins/fpga-verilog2001
  ```

### 自动探测与手动指定 EDA 路径
首次调用 `eda_toolchain_info` 时，MCP Server 会自动探测你电脑的 ModelSim / Vivado / Lattice Diamond 路径（检查环境变量、`PATH`、常见磁盘目录与 Windows 开始菜单快捷方式）并缓存到 `${PLUGIN_DATA}/eda_config.json`。

如果你的 EDA 装在非常规路径，也可通过以下任一方式指定：
1. 设置环境变量：`EDA_MODELSIM_BIN`、`EDA_VIVADO_BIN`（或 `XILINX_VIVADO`）、`EDA_DIAMOND_BIN`；
2. 或编辑 `${PLUGIN_DATA}/eda_config.json`（格式参考 `mcp_server/eda_config.example.json`）；
3. 安装/升级新版本 EDA 后，在对话中让 Antigravity 调用 `eda_toolchain_info(rescan=true)` 即可刷新缓存。

---

## 插件内容总览

### 1. 全局常驻规则 (`rules/AGENTS.md`)
- **严格 Verilog-2001 护栏**：禁用 SystemVerilog 语法（`logic`、`always_ff`、`always_comb`、`enum`、`.*`、`+=` 等）与 Verilog-2005+ 的 `$clog2`（兼容旧版 Synplify Pro / ECP3 与 `-g2001`）。
- **双厂商架构意识**：自动区分 AMD Vivado/Zynq 与 Lattice Diamond（ECP3 / ECP5 / MachXO）的原语、综合属性、BRAM/EBR/DSP 推断与复位规则。
- **硬件安全底线**：默认审查跨时钟域（CDC）、Latch、位宽截断与不可综合结构。

### 2. 5 个按需加载专业技能 (`skills/`)
- **`local-eda-mcp`**：本地三引擎 MCP 闭环开发工作流（Lint -> 仿真 -> 综合/实现 -> 报告排障）。
- **`amd-vivado-zynq`**：Vivado XDC/Tcl 批处理模板、BRAM/DSP/XPM 推断，以及 **Zynq-7000 / Zynq US+ PS-PL**（GP/HPM/HP/HPC/ACP、AXI4-Lite/Stream、`proc_sys_reset`、EMIO、`IRQ_F2P`、`.hdf`/`.xsa`）。
- **`lattice-diamond-ecp`**：**ECP3 vs ECP5 vs MachXO2/3 原语严格对照**（`EHXPLLF`/`EHXPLLL`、`MULT18X18C`/`D`、`ALU54A`/`B`、`DP16KC`/`D`、`IDDRXD1`/`X1F`）、Synplify Pro (`.fdc`) / LSE (`.ldc`) / `.lpf` 约束与 Diamond Tcl。
- **`verilog2001-tb-sim`**：严格 Verilog-2001 自检 Testbench 模板（看门狗、自检 task、VCD/FST 波形导出）、`xsim`/`iverilog`/`ModelSim` 命令及 Lattice `GSR`/`PUR` 与 Xilinx `glbl` 仿真要点。
- **`rtl-engineering-cdc`**：常量 `clog2`、三段式 FSM + Mermaid 状态机可视化、可移植 CDC 同步模式（2-FF、脉冲、握手、格雷码异步 FIFO、复位桥）、规范命名端口例化与综合前 Lint 清单。

### 3. 专职审查子代理 (`agents/rtl-reviewer.md`)
- **`rtl-reviewer`**：只读 FPGA RTL 签核审查专家，输出 P0/P1/P2 分级问题清单与严格 Verilog-2001 修复建议。

### 4. 本地三引擎 EDA MCP Server (`mcp_config.json` + `mcp_server/`)
提供 **9 个结构化 MCP 工具**（服务名 `fpga-verilog2001-eda`）：
1. `eda_toolchain_info`：自动探测/查看本机三套 EDA 工具、License 与 Lattice 仿真库（支持 `rescan: true`）
2. `modelsim_lint`：`vlog -vlog01compat -lint` 秒级严格 Verilog-2001 语法/Lint 检查
3. `modelsim_sim`：`vsim -batch` 批处理仿真（支持 `ecp3`/`ecp5u`/`machxo2`/`machxo3l`/`xilinx_glbl`）或 `gui: true` 波形窗口
4. `vivado_xsim`：Vivado 原生 `xvlog -> xelab -> xsim` 批处理仿真
5. `vivado_run_tcl`：执行任意 Vivado 批处理 Tcl 脚本（`.xpr`、Zynq BD、IP、报告查询等）
6. `vivado_quick_flow`：一键 Non-Project 综合 / 实现 / 比特流，自动解析 `WNS/TNS/WHS` 与资源占用
7. `diamond_run_tcl`：调用 Lattice Diamond `pnmainc`/`diamondc` 执行任意 Tcl 脚本
8. `diamond_build`：一键新建/打开 `.ldf` 并执行 Synthesis / Map / PAR / Bitgen，自动解析 `.srr`/`.mrp`/`.par`/`.twr`
9. `eda_parse_reports`：快速汇总已有 Vivado 或 Diamond 报告目录/文件
