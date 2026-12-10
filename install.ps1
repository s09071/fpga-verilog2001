<#
.SYNOPSIS
  One-click installer for the Antigravity FPGA Verilog-2001 Plugin (AMD / Zynq & Lattice) on Windows.
.PARAMETER Workspace
  Optional project root path to install as a workspace-scoped plugin (.agents/plugins/fpga-verilog2001).
  If omitted, installs globally to $env:USERPROFILE\.gemini\config\plugins\fpga-verilog2001.
#>
param(
    [string]$Workspace = ""
)

$ErrorActionPreference = "Stop"
$SourceDir = Split-Path -Parent $MyInvocation.MyCommand.Path

if ($Workspace -ne "") {
    $TargetBase = Join-Path (Resolve-Path $Workspace) ".agents\plugins"
    $ScopeLabel = "Workspace ($Workspace)"
} else {
    $TargetBase = Join-Path $env:USERPROFILE ".gemini\config\plugins"
    $ScopeLabel = "Global ($TargetBase)"
}

$TargetDir = Join-Path $TargetBase "fpga-verilog2001"
Write-Host "Installing fpga-verilog2001 plugin -> $TargetDir [$ScopeLabel]" -ForegroundColor Cyan

New-Item -ItemType Directory -Path $TargetBase -Force | Out-Null
if (Test-Path $TargetDir) {
    Remove-Item -Path $TargetDir -Recurse -Force
}
New-Item -ItemType Directory -Path $TargetDir -Force | Out-Null

$ItemsToCopy = @(
    "plugin.json",
    "README.md",
    "mcp_config.json",
    "assets",
    "rules",
    "skills",
    "agents",
    "mcp_server"
)

foreach ($item in $ItemsToCopy) {
    $srcPath = Join-Path $SourceDir $item
    if (Test-Path $srcPath) {
        Copy-Item -Path $srcPath -Destination (Join-Path $TargetDir $item) -Recurse -Force
    }
}

# Remove any stale bytecode caches
Get-ChildItem -Path $TargetDir -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force

# Check Python 3 availability for the bundled local EDA MCP server
$pyCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pyCmd) {
    Write-Warning "Python 3 ('python') was not found on PATH. Rules/Skills/Reviewer still work, but the local EDA MCP server requires Python 3 on PATH."
} else {
    Write-Host "Python detected: $($pyCmd.Source)" -ForegroundColor Green
    $serverScript = Join-Path $TargetDir "mcp_server\eda_mcp_server.py"
    $env:PLUGIN_ROOT = $TargetDir.Replace("\", "/")
    $env:PLUGIN_DATA = (Join-Path $env:USERPROFILE ".gemini\antigravity\plugin_data\fpga-verilog2001").Replace("\", "/")

    Write-Host "Running automatic local EDA toolchain detection (ModelSim / Vivado / Lattice Diamond)..." -ForegroundColor Cyan
    $probePy = @"
import json, subprocess, sys
p = subprocess.Popen(['python', '-u', r'$serverScript'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding='utf-8')
def rpc(i, m, params=None):
    msg = {'jsonrpc':'2.0','id':i,'method':m}
    if params is not None: msg['params'] = params
    p.stdin.write(json.dumps(msg) + '\n'); p.stdin.flush()
    return json.loads(p.stdout.readline())
rpc(1, 'initialize', {'protocolVersion':'2025-03-26'})
res = json.loads(rpc(2, 'tools/call', {'name':'eda_toolchain_info','arguments':{'rescan':True}})['result']['content'][0]['text'])
print('  Config cache :', res['config_file'])
print('  ModelSim     :', 'FOUND -> ' + res['modelsim']['vlog'] if res['modelsim']['available'] else 'Not detected')
print('  Vivado       :', 'FOUND (' + res['vivado']['version'] + ') -> ' + res['vivado']['vivado'] if res['vivado']['available'] else 'Not detected')
print('  Diamond      :', 'FOUND (' + res['diamond']['version'] + ') -> ' + res['diamond']['pnmainc'] if res['diamond']['available'] else 'Not detected')
p.stdin.close(); p.wait(timeout=5)
"@
    & python -c $probePy
}

Write-Host ""
Write-Host "Installation complete! Open Antigravity -> Customizations -> Installed to verify 'fpga-verilog2001'." -ForegroundColor Green
