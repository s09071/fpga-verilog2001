#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_BASE="${HOME}/.gemini/config/plugins"

if [[ "${1:-}" == "--workspace" && -n "${2:-}" ]]; then
  TARGET_BASE="$(cd "$2" && pwd)/.agents/plugins"
fi

TARGET_DIR="${TARGET_BASE}/fpga-verilog2001"
echo "Installing fpga-verilog2001 plugin -> ${TARGET_DIR}"

mkdir -p "${TARGET_BASE}"
rm -rf "${TARGET_DIR}"
mkdir -p "${TARGET_DIR}"

for item in plugin.json README.md mcp_config.json assets rules skills agents mcp_server; do
  if [[ -e "${SCRIPT_DIR}/${item}" ]]; then
    cp -R "${SCRIPT_DIR}/${item}" "${TARGET_DIR}/${item}"
  fi
done

find "${TARGET_DIR}" -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true
chmod +x "${TARGET_DIR}/mcp_server/eda_mcp_server.py" || true

# On systems where only python3 exists (no `python` alias), adjust mcp_config.json cleanly
if ! command -v python >/dev/null 2>&1 && command -v python3 >/dev/null 2>&1; then
  python3 -c "import json; p='${TARGET_DIR}/mcp_config.json'; d=json.load(open(p)); d['mcpServers']['fpga-verilog2001-eda']['command']='python3'; json.dump(d, open(p,'w'), indent=2)"
  echo "Adjusted mcp_config.json command to 'python3'."
fi

echo "Installation complete! Open Antigravity -> Customizations -> Installed to verify 'fpga-verilog2001'."
