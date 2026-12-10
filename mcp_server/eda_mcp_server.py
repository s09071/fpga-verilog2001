#!/usr/bin/env python3
"""
Portable Local 3-Engine FPGA EDA MCP Server (Stdio JSON-RPC 2.0, Python stdlib only)
Auto-detects and drives local ModelSim/Questa, AMD/Xilinx Vivado, and Lattice Diamond.
Zero external Python dependencies; works across machines via ${PLUGIN_ROOT} and ${PLUGIN_DATA}.
"""

import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional


SERVER_NAME = "fpga-verilog2001-eda"
SERVER_VERSION = "1.2.0"
DEFAULT_PROTOCOL_VERSION = "2025-03-26"
SCRIPT_DIR = Path(__file__).resolve().parent
PLUGIN_ROOT = Path(os.environ.get("PLUGIN_ROOT", str(SCRIPT_DIR.parent))).resolve()
PLUGIN_DATA = Path(os.environ.get("PLUGIN_DATA", str(Path.home() / ".gemini" / "antigravity" / "plugin_data" / "fpga-verilog2001"))).resolve()
DATA_CONFIG_PATH = PLUGIN_DATA / "eda_config.json"
LOCAL_CONFIG_PATH = SCRIPT_DIR / "eda_config.json"


# ============================================================================
# Automatic Cross-Machine EDA Toolchain Detection
# ============================================================================

def _existing_windows_drives() -> List[str]:
    if os.name != "nt":
        return []
    drives: List[str] = []
    for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
        root = f"{letter}:\\"
        if os.path.exists(root):
            drives.append(root)
    return drives


def _version_sort_key(path_str: str) -> List[Any]:
    nums = [int(x) for x in re.findall(r"\d+", path_str)]
    return nums if nums else [0]


def _pick_latest(candidates: List[str]) -> Optional[str]:
    valid = [str(Path(p).resolve()) for p in candidates if p and os.path.isfile(p)]
    if not valid:
        return None
    valid = sorted(set(valid), key=_version_sort_key, reverse=True)
    return valid[0]


def _scan_windows_start_menu_shortcuts() -> Dict[str, List[str]]:
    found: Dict[str, List[str]] = {"modelsim": [], "vivado": [], "diamond": []}
    if os.name != "nt":
        return found
    ps_script = (
        "$sm = @(\"$env:ProgramData\\Microsoft\\Windows\\Start Menu\\Programs\", "
        "\"$env:APPDATA\\Microsoft\\Windows\\Start Menu\\Programs\"); "
        "$sh = New-Object -ComObject WScript.Shell; "
        "foreach ($s in $sm) { "
        "Get-ChildItem $s -Recurse -Filter *.lnk -ErrorAction SilentlyContinue | "
        "Where-Object { $_.Name -match 'Vivado|Diamond|ModelSim|Questa|Lattice' } | "
        "ForEach-Object { $l = $sh.CreateShortcut($_.FullName); "
        "Write-Output ($_.Name + '|' + $l.TargetPath + '|' + $l.Arguments) } }"
    )
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=15,
            creationflags=creationflags,
            check=False,
        )
        text = res.stdout.decode("utf-8", errors="replace")
    except Exception:
        return found

    for line in text.splitlines():
        parts = line.split("|")
        if len(parts) < 3:
            continue
        blob = f"{parts[1]} {parts[2]}"
        # Extract Windows executable/batch paths from target or arguments
        for m in re.finditer(r"([A-Za-z]:\\[^\"']+?\.(?:exe|bat))", blob, re.IGNORECASE):
            cand = m.group(1).strip()
            low = cand.lower()
            if "vivado.bat" in low and os.path.isfile(cand):
                found["vivado"].append(cand)
            elif ("pnmain.exe" in low or "pnmainc.exe" in low) and os.path.isfile(cand):
                bin_dir = Path(cand).parent
                pnmainc = bin_dir / "pnmainc.exe"
                if pnmainc.is_file():
                    found["diamond"].append(str(pnmainc))
            elif ("modelsim.exe" in low or "vsim.exe" in low or "vlog.exe" in low) and os.path.isfile(cand):
                bin_dir = Path(cand).parent
                vlog = bin_dir / "vlog.exe"
                if vlog.is_file():
                    found["modelsim"].append(str(vlog))
    return found


def _derive_modelsim_cfg(vlog_path: Optional[str]) -> Dict[str, str]:
    if not vlog_path or not os.path.isfile(vlog_path):
        return {"bin_dir": "", "vlog": "", "vsim": "", "vlib": "", "vmap": "", "license_file": ""}
    bin_dir = Path(vlog_path).resolve().parent
    ext = ".exe" if os.name == "nt" else ""
    root_dir = bin_dir.parent
    lic = os.environ.get("MGLS_LICENSE_FILE", "")
    if not lic:
        for cand in (root_dir / "LICENSE.TXT", root_dir / "license.dat"):
            if cand.is_file():
                lic = str(cand)
                break
    return {
        "bin_dir": str(bin_dir),
        "vlog": str(bin_dir / f"vlog{ext}"),
        "vsim": str(bin_dir / f"vsim{ext}"),
        "vlib": str(bin_dir / f"vlib{ext}"),
        "vmap": str(bin_dir / f"vmap{ext}"),
        "license_file": lic,
    }


def _derive_vivado_cfg(vivado_path: Optional[str]) -> Dict[str, str]:
    if not vivado_path or not os.path.isfile(vivado_path):
        return {
            "version": "", "root_dir": "", "bin_dir": "",
            "vivado": "", "xvlog": "", "xelab": "", "xsim": "", "glbl": "",
        }
    bin_dir = Path(vivado_path).resolve().parent
    root_dir = bin_dir.parent
    ext = ".bat" if os.name == "nt" else ""
    ver_m = re.search(r"(20\d{2}\.\d+)", str(root_dir))
    version = ver_m.group(1) if ver_m else root_dir.name
    glbl = root_dir / "data" / "verilog" / "src" / "glbl.v"
    return {
        "version": version,
        "root_dir": str(root_dir),
        "bin_dir": str(bin_dir),
        "vivado": str(bin_dir / f"vivado{ext}"),
        "xvlog": str(bin_dir / f"xvlog{ext}"),
        "xelab": str(bin_dir / f"xelab{ext}"),
        "xsim": str(bin_dir / f"xsim{ext}"),
        "glbl": str(glbl) if glbl.is_file() else "",
    }


def _derive_diamond_cfg(pnmainc_path: Optional[str]) -> Dict[str, str]:
    if not pnmainc_path or not os.path.isfile(pnmainc_path):
        return {
            "version": "", "root_dir": "", "bin_dir": "",
            "pnmainc": "", "pnmain": "", "synpwrap": "",
            "sim_verilog_dir": "", "license_file": "", "lattice_ini_path": "",
        }
    bin_dir = Path(pnmainc_path).resolve().parent
    # bin/nt64 -> root is bin_dir.parent.parent
    root_dir = bin_dir.parent.parent if bin_dir.parent.name.lower() == "bin" else bin_dir.parent
    ext = ".exe" if os.name == "nt" else ""
    sim_dir = root_dir / "cae_library" / "simulation" / "verilog"
    lic = os.environ.get("LM_LICENSE_FILE", "")
    if not lic:
        cand_lic = root_dir / "license" / "license.dat"
        if cand_lic.is_file():
            lic = str(cand_lic)
    ini_path = os.environ.get("LATTICE_INI_PATH", "")
    if not ini_path and os.path.isdir(r"C:\lsc_env"):
        ini_path = r"C:\lsc_env"
    return {
        "version": root_dir.name,
        "root_dir": str(root_dir),
        "bin_dir": str(bin_dir),
        "pnmainc": str(Path(pnmainc_path).resolve()),
        "pnmain": str(bin_dir / f"pnmain{ext}"),
        "synpwrap": str(bin_dir / f"synpwrap{ext}"),
        "sim_verilog_dir": str(sim_dir) if sim_dir.is_dir() else "",
        "license_file": lic,
        "lattice_ini_path": ini_path,
    }


def detect_toolchains() -> Dict[str, Any]:
    ms_cands: List[str] = []
    viv_cands: List[str] = []
    dia_cands: List[str] = []

    # 1. Explicit environment variable overrides
    ext_exe = ".exe" if os.name == "nt" else ""
    ext_bat = ".bat" if os.name == "nt" else ""

    for env_key in ("EDA_MODELSIM_BIN", "MODELSIM_BIN"):
        val = os.environ.get(env_key)
        if val:
            ms_cands.append(str(Path(val) / f"vlog{ext_exe}"))

    for env_key in ("EDA_VIVADO_BIN", "VIVADO_BIN"):
        val = os.environ.get(env_key)
        if val:
            viv_cands.append(str(Path(val) / f"vivado{ext_bat}"))
    if os.environ.get("XILINX_VIVADO"):
        viv_cands.append(str(Path(os.environ["XILINX_VIVADO"]) / "bin" / f"vivado{ext_bat}"))

    for env_key in ("EDA_DIAMOND_BIN", "DIAMOND_BIN"):
        val = os.environ.get(env_key)
        if val:
            dia_cands.append(str(Path(val) / ("pnmainc.exe" if os.name == "nt" else "diamondc")))

    # 2. System PATH
    w_vlog = shutil.which("vlog")
    if w_vlog:
        ms_cands.append(w_vlog)
    w_viv = shutil.which("vivado.bat" if os.name == "nt" else "vivado")
    if w_viv:
        viv_cands.append(w_viv)
    w_dia = shutil.which("pnmainc.exe" if os.name == "nt" else "diamondc")
    if w_dia:
        dia_cands.append(w_dia)

    # 3. Common filesystem install roots
    if os.name == "nt":
        for drv in _existing_windows_drives():
            for pat in (
                f"{drv}modeltech*\\win64\\vlog.exe",
                f"{drv}questasim*\\win64\\vlog.exe",
                f"{drv}ModelSim*\\win64\\vlog.exe",
                f"{drv}soft\\modeltech*\\win64\\vlog.exe",
                f"{drv}soft\\questasim*\\win64\\vlog.exe",
                f"{drv}EDA\\modeltech*\\win64\\vlog.exe",
                f"{drv}MentorGraphics\\*\\win64\\vlog.exe",
                f"{drv}intelFPGA*\\*\\modelsim_*\\win32aloem\\vlog.exe",
                f"{drv}intelFPGA*\\*\\questa_*\\win64\\vlog.exe",
            ):
                ms_cands.extend(glob.glob(pat))

            for pat in (
                f"{drv}Xilinx\\Vivado\\*\\bin\\vivado.bat",
                f"{drv}AMD\\Vivado\\*\\bin\\vivado.bat",
                f"{drv}Xilinx\\*\\Vivado\\bin\\vivado.bat",
                f"{drv}AMD\\*\\Vivado\\bin\\vivado.bat",
                f"{drv}soft\\Xilinx\\Vivado\\*\\bin\\vivado.bat",
                f"{drv}EDA\\Xilinx\\Vivado\\*\\bin\\vivado.bat",
                f"{drv}Tools\\Xilinx\\Vivado\\*\\bin\\vivado.bat",
            ):
                viv_cands.extend(glob.glob(pat))

            for pat in (
                f"{drv}lscc\\diamond\\*\\bin\\nt64\\pnmainc.exe",
                f"{drv}Diamond\\diamond\\*\\bin\\nt64\\pnmainc.exe",
                f"{drv}Lattice\\diamond\\*\\bin\\nt64\\pnmainc.exe",
                f"{drv}soft\\Diamond\\diamond\\*\\bin\\nt64\\pnmainc.exe",
                f"{drv}EDA\\Diamond\\diamond\\*\\bin\\nt64\\pnmainc.exe",
                f"{drv}Program Files\\Lattice\\diamond\\*\\bin\\nt64\\pnmainc.exe",
            ):
                dia_cands.extend(glob.glob(pat))

        # 4. Windows Start Menu shortcut fallback if any engine is still missing
        if not _pick_latest(ms_cands) or not _pick_latest(viv_cands) or not _pick_latest(dia_cands):
            sm = _scan_windows_start_menu_shortcuts()
            ms_cands.extend(sm["modelsim"])
            viv_cands.extend(sm["vivado"])
            dia_cands.extend(sm["diamond"])
    else:
        for pat in ("/opt/mentor/*/bin/vlog", "/opt/modelsim*/bin/vlog", "/opt/questa*/bin/vlog"):
            ms_cands.extend(glob.glob(pat))
        for pat in ("/opt/Xilinx/Vivado/*/bin/vivado", "/tools/Xilinx/Vivado/*/bin/vivado", "/opt/AMD/Vivado/*/bin/vivado"):
            viv_cands.extend(glob.glob(pat))
        for pat in ("/usr/local/diamond/*/bin/lin64/diamondc", "/opt/lscc/diamond/*/bin/lin64/diamondc"):
            dia_cands.extend(glob.glob(pat))

    return {
        "modelsim": _derive_modelsim_cfg(_pick_latest(ms_cands)),
        "vivado": _derive_vivado_cfg(_pick_latest(viv_cands)),
        "diamond": _derive_diamond_cfg(_pick_latest(dia_cands)),
        "auto_detected": True,
    }


def _merge_cfg(detected: Dict[str, Any], user_cfg: Dict[str, Any]) -> Dict[str, Any]:
    merged = json.loads(json.dumps(detected))
    for section in ("modelsim", "vivado", "diamond"):
        override = user_cfg.get(section)
        if isinstance(override, dict):
            for k, v in override.items():
                if v:
                    # Only override path keys if non-empty (and for primary executables, if they exist)
                    if k in ("vlog", "vsim", "vivado", "pnmainc") and not os.path.exists(str(v)):
                        continue
                    merged[section][k] = v
    return merged


def save_data_config(cfg: Dict[str, Any]) -> None:
    try:
        PLUGIN_DATA.mkdir(parents=True, exist_ok=True)
        with open(DATA_CONFIG_PATH, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, ensure_ascii=False, indent=2)
    except Exception:
        pass


def load_config(force_rescan: bool = False) -> Dict[str, Any]:
    user_cfg: Dict[str, Any] = {}
    if not force_rescan:
        for path in (DATA_CONFIG_PATH, LOCAL_CONFIG_PATH):
            if path.is_file():
                try:
                    with open(path, "r", encoding="utf-8") as fh:
                        user_cfg = json.load(fh)
                    break
                except Exception:
                    pass

    # Verify if cached config already has valid executables; otherwise auto-detect
    def _has_any_valid(c: Dict[str, Any]) -> bool:
        return any([
            os.path.isfile(c.get("modelsim", {}).get("vlog", "")),
            os.path.isfile(c.get("vivado", {}).get("vivado", "")),
            os.path.isfile(c.get("diamond", {}).get("pnmainc", "")),
        ])

    if not force_rescan and user_cfg and _has_any_valid(user_cfg):
        # Fill any missing engines via auto-detect without discarding valid overrides
        if all([
            os.path.isfile(user_cfg.get("modelsim", {}).get("vlog", "")),
            os.path.isfile(user_cfg.get("vivado", {}).get("vivado", "")),
            os.path.isfile(user_cfg.get("diamond", {}).get("pnmainc", "")),
        ]):
            return user_cfg
        detected = detect_toolchains()
        merged = _merge_cfg(detected, user_cfg)
        save_data_config(merged)
        return merged

    detected = detect_toolchains()
    merged = _merge_cfg(detected, user_cfg) if user_cfg and not force_rescan else detected
    save_data_config(merged)
    return merged


# ============================================================================
# Path, Environment & Subprocess Helpers
# ============================================================================

def to_tcl_path(path_str: str) -> str:
    return str(Path(path_str).resolve()).replace("\\", "/")


def resolve_files(work_dir: Path, files: Optional[List[str]]) -> List[Path]:
    resolved: List[Path] = []
    if not files:
        return resolved
    for item in files:
        p = Path(item)
        if not p.is_absolute():
            p = work_dir / p
        resolved.append(p.resolve())
    return resolved


def ensure_work_dir(work_dir_str: str) -> Path:
    p = Path(work_dir_str).expanduser().resolve()
    p.mkdir(parents=True, exist_ok=True)
    return p


def require_exe(cfg: Dict[str, Any], engine: str, key: str) -> str:
    exe = cfg.get(engine, {}).get(key, "")
    if not exe or not os.path.isfile(exe):
        raise FileNotFoundError(
            f"{engine} executable '{key}' not found (configured: '{exe}'). "
            f"Run eda_toolchain_info with rescan=true or edit {DATA_CONFIG_PATH}."
        )
    return exe


def build_env(cfg: Dict[str, Any], engine: str) -> Dict[str, str]:
    env = os.environ.copy()
    if engine == "modelsim":
        lic = cfg["modelsim"].get("license_file")
        if lic and os.path.exists(lic) and not env.get("MGLS_LICENSE_FILE"):
            env["MGLS_LICENSE_FILE"] = lic
        bin_dir = cfg["modelsim"].get("bin_dir", "")
        if bin_dir:
            env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
    elif engine == "diamond":
        lic = cfg["diamond"].get("license_file")
        if lic and os.path.exists(lic) and not env.get("LM_LICENSE_FILE"):
            env["LM_LICENSE_FILE"] = lic
        ini = cfg["diamond"].get("lattice_ini_path")
        if ini and not env.get("LATTICE_INI_PATH"):
            env["LATTICE_INI_PATH"] = ini
        bin_dir = cfg["diamond"].get("bin_dir", "")
        if bin_dir:
            env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
    elif engine == "vivado":
        bin_dir = cfg["vivado"].get("bin_dir", "")
        if bin_dir:
            env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
    return env


def kill_process_tree(proc: subprocess.Popen) -> None:
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        except Exception:
            pass
    try:
        proc.kill()
    except Exception:
        pass


def run_subprocess(
    cmd: List[str],
    cwd: Path,
    env: Dict[str, str],
    timeout_sec: int = 300,
) -> Dict[str, Any]:
    start = time.time()
    exec_cmd = cmd
    if os.name == "nt" and cmd and cmd[0].lower().endswith((".bat", ".cmd")):
        exec_cmd = ["cmd.exe", "/c"] + cmd

    creationflags = 0
    if os.name == "nt":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    proc = subprocess.Popen(
        exec_cmd,
        cwd=str(cwd),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        creationflags=creationflags,
    )
    timed_out = False
    try:
        raw_out, _ = proc.communicate(timeout=timeout_sec)
        returncode = proc.returncode
    except subprocess.TimeoutExpired:
        timed_out = True
        kill_process_tree(proc)
        try:
            raw_out, _ = proc.communicate(timeout=5)
        except Exception:
            raw_out = b""
        returncode = -1

    elapsed = round(time.time() - start, 2)
    text = raw_out.decode("utf-8", errors="replace") if raw_out else ""
    return {
        "returncode": returncode,
        "timed_out": timed_out,
        "elapsed_sec": elapsed,
        "output": text,
    }


def tail_lines(text: str, max_lines: int = 60, max_chars: int = 6000) -> str:
    lines = text.splitlines()
    selected = "\n".join(lines[-max_lines:])
    if len(selected) > max_chars:
        selected = selected[-max_chars:]
    return selected


# ============================================================================
# Log / Report Parsers
# ============================================================================

def parse_modelsim_output(text: str) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    notes: List[str] = []
    sim_markers: List[str] = []

    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if re.search(r"\*\*\s*(Error|Fatal)", s, re.IGNORECASE):
            errors.append(s)
        elif re.search(r"\*\*\s*Warning", s, re.IGNORECASE):
            warnings.append(s)
        elif re.search(r"\[PASS\]|\[FAIL\]|\[TIMEOUT\]|Errors:\s*\d+", s, re.IGNORECASE):
            sim_markers.append(s)
        elif re.search(r"^\#\s*(Time:|Break in|\$finish)", s, re.IGNORECASE):
            notes.append(s)

    return {
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors[:40],
        "warnings": warnings[:40],
        "sim_markers": sim_markers[:30],
        "notes": notes[:15],
    }


def parse_vivado_log(text: str) -> Dict[str, Any]:
    errors: List[str] = []
    critical_warnings: List[str] = []
    latch_warnings: List[str] = []
    warning_count = 0

    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("ERROR:") or " ERROR:" in s:
            errors.append(s)
        elif s.startswith("CRITICAL WARNING:") or " CRITICAL WARNING:" in s:
            critical_warnings.append(s)
        elif s.startswith("WARNING:") or " WARNING:" in s:
            warning_count += 1
            if "latch" in s.lower() or "SYNTH 8-327" in s:
                latch_warnings.append(s)

    return {
        "error_count": len(errors),
        "critical_warning_count": len(critical_warnings),
        "warning_count": warning_count,
        "latch_warning_count": len(latch_warnings),
        "errors": errors[:40],
        "critical_warnings": critical_warnings[:40],
        "latch_warnings": latch_warnings[:20],
    }


def parse_vivado_timing_report(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8", errors="replace")
    result: Dict[str, Any] = {"report": str(path)}
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if "WNS(ns)" in line and "TNS(ns)" in line and "WHS(ns)" in line:
            for j in range(i + 1, min(i + 6, len(lines))):
                tokens = lines[j].strip().split()
                if len(tokens) >= 8 and re.match(r"^-?\d+(\.\d+)?$|^NA$", tokens[0]):
                    result["wns_ns"] = tokens[0]
                    result["tns_ns"] = tokens[1]
                    result["tns_failing_endpoints"] = tokens[2]
                    result["tns_total_endpoints"] = tokens[3]
                    result["whs_ns"] = tokens[4]
                    result["ths_ns"] = tokens[5]
                    result["ths_failing_endpoints"] = tokens[6]
                    result["ths_total_endpoints"] = tokens[7]
                    break
            break
    if "All user specified timing constraints are met." in text:
        result["timing_met"] = True
    elif "Timing constraints are not met." in text:
        result["timing_met"] = False
    return result


def parse_vivado_util_report(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8", errors="replace")
    metrics: Dict[str, Any] = {"report": str(path)}
    patterns = {
        "slice_luts": r"\|\s*(?:Slice LUTs\*?|CLB LUTs\*?)\s*\|\s*(\d+)\s*\|\s*\d+\s*\|\s*(\d+)\s*\|\s*([0-9.<]+)",
        "slice_registers": r"\|\s*(?:Slice Registers|CLB Registers)\s*\|\s*(\d+)\s*\|\s*\d+\s*\|\s*(\d+)\s*\|\s*([0-9.<]+)",
        "bram_tile": r"\|\s*Block RAM Tile\s*\|\s*([0-9.]+)\s*\|\s*\d+\s*\|\s*(\d+)\s*\|\s*([0-9.<]+)",
        "dsps": r"\|\s*DSPs\s*\|\s*(\d+)\s*\|\s*\d+\s*\|\s*(\d+)\s*\|\s*([0-9.<]+)",
        "bonded_iob": r"\|\s*Bonded IOB\s*\|\s*(\d+)\s*\|\s*\d+\s*\|\s*(\d+)\s*\|\s*([0-9.<]+)",
    }
    for key, pat in patterns.items():
        m = re.search(pat, text)
        if m:
            metrics[key] = {
                "used": m.group(1),
                "available": m.group(2),
                "util_pct": m.group(3),
            }
    return metrics


def parse_diamond_impl_dir(impl_dir: Path) -> Dict[str, Any]:
    summary: Dict[str, Any] = {
        "impl_dir": str(impl_dir),
        "files_found": {},
        "errors": [],
        "warnings_sample": [],
        "utilization": {},
        "timing": {},
    }
    if not impl_dir.exists():
        return summary

    srr_files = sorted(impl_dir.glob("*.srr"), key=lambda p: p.stat().st_mtime, reverse=True)
    if srr_files:
        srr = srr_files[0]
        summary["files_found"]["srr"] = str(srr)
        srr_text = srr.read_text(encoding="utf-8", errors="replace")
        for line in srr_text.splitlines():
            s = line.strip()
            if s.startswith("@E:") or "ERROR -" in s:
                summary["errors"].append(f"[SRR] {s}")
            elif s.startswith("@W:") and len(summary["warnings_sample"]) < 25:
                summary["warnings_sample"].append(f"[SRR] {s}")
            elif "Requested Frequency" in s or "Estimated Frequency" in s or "Total LUTs:" in s:
                summary["timing"].setdefault("synplify_notes", []).append(s)

    mrp_files = sorted(impl_dir.glob("*.mrp"), key=lambda p: p.stat().st_mtime, reverse=True)
    if mrp_files:
        mrp = mrp_files[0]
        summary["files_found"]["mrp"] = str(mrp)
        mrp_text = mrp.read_text(encoding="utf-8", errors="replace")
        for label, pat in [
            ("registers", r"Number of registers:\s*(\d+\s+out of\s+\d+\s*\([^)]+\))"),
            ("slices", r"Number of SLICEs:\s*(\d+\s+out of\s+\d+\s*\([^)]+\))"),
            ("lut4", r"Number of LUT4s:\s*(\d+\s+out of\s+\d+\s*\([^)]+\))"),
            ("ebr", r"Number of block RAMs:\s*(\d+\s+out of\s+\d+\s*\([^)]+\))"),
            ("dsp", r"Number of MULT\w+s?:\s*(\d+\s+out of\s+\d+\s*\([^)]+\))"),
            ("pll", r"Number of PLLs:\s*(\d+\s+out of\s+\d+\s*\([^)]+\))"),
            ("pio", r"Number of PIO sites used:\s*(\d+\s+out of\s+\d+\s*\([^)]+\))"),
        ]:
            m = re.search(pat, mrp_text, re.IGNORECASE)
            if m:
                summary["utilization"][label] = m.group(1)
        for line in mrp_text.splitlines():
            s = line.strip()
            if s.startswith("ERROR -"):
                summary["errors"].append(f"[MRP] {s}")
            elif s.startswith("WARNING -") and len(summary["warnings_sample"]) < 35:
                summary["warnings_sample"].append(f"[MRP] {s}")

    par_files = sorted(impl_dir.glob("*.par"), key=lambda p: p.stat().st_mtime, reverse=True)
    if par_files:
        par = par_files[0]
        summary["files_found"]["par"] = str(par)
        par_text = par.read_text(encoding="utf-8", errors="replace")
        m_score = re.search(r"Timing score\s*:\s*(\d+)", par_text, re.IGNORECASE)
        if m_score:
            summary["timing"]["par_timing_score"] = int(m_score.group(1))
        if re.search(r"All signals are completely routed\.", par_text):
            summary["timing"]["routing_complete"] = True

    twr_files = sorted(impl_dir.glob("*.twr"), key=lambda p: p.stat().st_mtime, reverse=True)
    if twr_files:
        twr = twr_files[0]
        summary["files_found"]["twr"] = str(twr)
        twr_text = twr.read_text(encoding="utf-8", errors="replace")
        m_err = re.search(r"Report Summary.*?(?=\n\n|\Z)", twr_text, re.DOTALL)
        if m_err:
            summary["timing"]["trace_summary"] = m_err.group(0).strip()[:1200]
        m_tot = re.search(r"(\d+)\s+timing errors?", twr_text, re.IGNORECASE)
        if m_tot:
            summary["timing"]["trace_timing_errors"] = int(m_tot.group(1))

    summary["error_count"] = len(summary["errors"])
    summary["errors"] = summary["errors"][:40]
    return summary


# ============================================================================
# Tool Implementations
# ============================================================================

def tool_eda_toolchain_info(cfg: Dict[str, Any], args: Dict[str, Any]) -> Dict[str, Any]:
    if args.get("rescan", False):
        fresh = load_config(force_rescan=True)
        cfg.clear()
        cfg.update(fresh)

    ms = cfg["modelsim"]
    viv = cfg["vivado"]
    dia = cfg["diamond"]

    sim_dir = Path(dia["sim_verilog_dir"]) if dia.get("sim_verilog_dir") else None
    dia_libs = sorted([p.name for p in sim_dir.iterdir() if p.is_dir()]) if (sim_dir and sim_dir.is_dir()) else []

    return {
        "plugin_root": str(PLUGIN_ROOT),
        "config_file": str(DATA_CONFIG_PATH),
        "modelsim": {
            "available": os.path.isfile(ms.get("vlog", "")) and os.path.isfile(ms.get("vsim", "")),
            "vlog": ms.get("vlog", ""),
            "vsim": ms.get("vsim", ""),
            "vlib": ms.get("vlib", ""),
            "license_exists": bool(ms.get("license_file") and os.path.exists(ms["license_file"])),
        },
        "vivado": {
            "available": os.path.isfile(viv.get("vivado", "")),
            "version": viv.get("version", ""),
            "vivado": viv.get("vivado", ""),
            "xvlog": viv.get("xvlog", ""),
            "xelab": viv.get("xelab", ""),
            "xsim": viv.get("xsim", ""),
            "glbl_exists": bool(viv.get("glbl") and os.path.isfile(viv["glbl"])),
        },
        "diamond": {
            "available": os.path.isfile(dia.get("pnmainc", "")),
            "version": dia.get("version", ""),
            "pnmainc": dia.get("pnmainc", ""),
            "synpwrap": dia.get("synpwrap", ""),
            "license_exists": bool(dia.get("license_file") and os.path.exists(dia["license_file"])),
            "sim_verilog_libs": dia_libs,
        },
    }


def tool_modelsim_lint(cfg: Dict[str, Any], args: Dict[str, Any]) -> Dict[str, Any]:
    vlog_exe = require_exe(cfg, "modelsim", "vlog")
    vlib_exe = require_exe(cfg, "modelsim", "vlib")
    work_dir = ensure_work_dir(args["work_dir"])
    files = resolve_files(work_dir, args.get("files", []))
    if not files:
        raise ValueError("'files' must be a non-empty list of Verilog files.")
    missing = [str(f) for f in files if not f.exists()]
    if missing:
        raise FileNotFoundError(f"Missing Verilog files: {missing}")

    lib_name = args.get("lib_name", "work")
    strict_2001 = args.get("strict_2001", True)
    timeout_sec = int(args.get("timeout_sec", 120))
    env = build_env(cfg, "modelsim")

    lib_path = work_dir / lib_name
    if not lib_path.exists():
        run_subprocess([vlib_exe, lib_name], work_dir, env, timeout_sec=30)

    cmd = [vlog_exe, "-work", lib_name, "-lint"]
    if strict_2001:
        cmd.append("-vlog01compat")
    for inc in args.get("include_dirs", []) or []:
        inc_p = Path(inc)
        if not inc_p.is_absolute():
            inc_p = work_dir / inc_p
        cmd.append(f"+incdir+{inc_p.resolve()}")
    for d in args.get("defines", []) or []:
        cmd.append(f"+define+{d}")
    for extra in args.get("extra_args", []) or []:
        cmd.append(str(extra))
    cmd.extend([str(f) for f in files])

    res = run_subprocess(cmd, work_dir, env, timeout_sec=timeout_sec)
    parsed = parse_modelsim_output(res["output"])
    log_path = work_dir / "modelsim_lint.log"
    log_path.write_text(res["output"], encoding="utf-8", errors="replace")

    return {
        "passed": (res["returncode"] == 0) and (not res["timed_out"]) and (parsed["error_count"] == 0),
        "strict_2001": strict_2001,
        "returncode": res["returncode"],
        "timed_out": res["timed_out"],
        "elapsed_sec": res["elapsed_sec"],
        "log_file": str(log_path),
        **parsed,
        "output_tail": tail_lines(res["output"], max_lines=40),
    }


def tool_modelsim_sim(cfg: Dict[str, Any], args: Dict[str, Any]) -> Dict[str, Any]:
    vlog_exe = require_exe(cfg, "modelsim", "vlog")
    vsim_exe = require_exe(cfg, "modelsim", "vsim")
    vlib_exe = require_exe(cfg, "modelsim", "vlib")
    work_dir = ensure_work_dir(args["work_dir"])
    top_module = args["top_module"]
    files = resolve_files(work_dir, args.get("files", []))
    lib_name = args.get("lib_name", "work")
    strict_2001 = args.get("strict_2001", True)
    vendor_sim_lib = (args.get("vendor_sim_lib") or "none").lower()
    sim_time = args.get("sim_time", "all")
    gui = bool(args.get("gui", False))
    timeout_sec = int(args.get("timeout_sec", 180))
    env = build_env(cfg, "modelsim")

    lib_path = work_dir / lib_name
    if not lib_path.exists():
        run_subprocess([vlib_exe, lib_name], work_dir, env, timeout_sec=30)

    compile_report: Optional[Dict[str, Any]] = None
    if files:
        missing = [str(f) for f in files if not f.exists()]
        if missing:
            raise FileNotFoundError(f"Missing Verilog files: {missing}")

        vcmd = [vlog_exe, "-work", lib_name]
        if strict_2001:
            vcmd.append("-vlog01compat")
        for inc in args.get("include_dirs", []) or []:
            inc_p = Path(inc)
            if not inc_p.is_absolute():
                inc_p = work_dir / inc_p
            vcmd.append(f"+incdir+{inc_p.resolve()}")
        for d in args.get("defines", []) or []:
            vcmd.append(f"+define+{d}")

        dia_sim_root = Path(cfg["diamond"]["sim_verilog_dir"]) if cfg["diamond"].get("sim_verilog_dir") else None
        if vendor_sim_lib in ("ecp3", "ecp5u", "machxo2", "machxo3l") and dia_sim_root:
            fam_dir = dia_sim_root / vendor_sim_lib
            pmi_dir = dia_sim_root / "pmi"
            if fam_dir.exists():
                vcmd.extend(["-y", str(fam_dir), "+libext+.v"])
            if pmi_dir.exists():
                vcmd.extend(["-y", str(pmi_dir), "+libext+.v"])
        elif vendor_sim_lib == "xilinx_glbl" and cfg["vivado"].get("glbl"):
            glbl_p = Path(cfg["vivado"]["glbl"])
            if glbl_p.exists():
                vcmd.append(str(glbl_p))

        vcmd.extend([str(f) for f in files])
        cres = run_subprocess(vcmd, work_dir, env, timeout_sec=timeout_sec)
        cparsed = parse_modelsim_output(cres["output"])
        compile_report = {
            "passed": (cres["returncode"] == 0) and (cparsed["error_count"] == 0),
            "returncode": cres["returncode"],
            "elapsed_sec": cres["elapsed_sec"],
            **cparsed,
        }
        if not compile_report["passed"]:
            return {
                "passed": False,
                "stage_failed": "compile",
                "compile": compile_report,
                "output_tail": tail_lines(cres["output"], max_lines=50),
            }

    top_targets = [f"{lib_name}.{top_module}"]
    if vendor_sim_lib == "xilinx_glbl":
        top_targets.append(f"{lib_name}.glbl")

    run_cmd_str = "run -all" if sim_time == "all" else f"run {sim_time}"

    if gui:
        do_file = work_dir / f"wave_{top_module}.do"
        do_file.write_text(f"add wave -r /*\n{run_cmd_str}\nwave zoom full\n", encoding="utf-8")
        scmd = [vsim_exe, "-voptargs=+acc", "-do", str(do_file)] + top_targets
        subprocess.Popen(scmd, cwd=str(work_dir), env=env)
        return {
            "passed": True,
            "mode": "gui_launched",
            "do_file": str(do_file),
            "compile": compile_report,
        }

    do_str = f"onfinish stop; onerror {{quit -f}}; {run_cmd_str}; quit -f"
    scmd = [vsim_exe, "-batch"]
    for pa in args.get("plusargs", []) or []:
        scmd.append(f"+{pa.lstrip('+')}")
    if args.get("dump_wlf", False):
        scmd.extend(["-wlf", f"{top_module}.wlf"])
    scmd.extend(["-do", do_str])
    scmd.extend(top_targets)

    sres = run_subprocess(scmd, work_dir, env, timeout_sec=timeout_sec)
    sparsed = parse_modelsim_output(sres["output"])
    log_path = work_dir / f"modelsim_sim_{top_module}.log"
    log_path.write_text(sres["output"], encoding="utf-8", errors="replace")

    has_fail_marker = any("[FAIL]" in m.upper() or "[TIMEOUT]" in m.upper() for m in sparsed["sim_markers"])
    passed = (sres["returncode"] == 0) and (not sres["timed_out"]) and (sparsed["error_count"] == 0) and (not has_fail_marker)

    return {
        "passed": passed,
        "returncode": sres["returncode"],
        "timed_out": sres["timed_out"],
        "elapsed_sec": sres["elapsed_sec"],
        "log_file": str(log_path),
        "compile": compile_report,
        "simulation": sparsed,
        "output_tail": tail_lines(sres["output"], max_lines=50),
    }


def tool_vivado_xsim(cfg: Dict[str, Any], args: Dict[str, Any]) -> Dict[str, Any]:
    xvlog_exe = require_exe(cfg, "vivado", "xvlog")
    xelab_exe = require_exe(cfg, "vivado", "xelab")
    xsim_exe = require_exe(cfg, "vivado", "xsim")
    work_dir = ensure_work_dir(args["work_dir"])
    top_module = args["top_module"]
    files = resolve_files(work_dir, args.get("files", []))
    if not files:
        raise ValueError("'files' must be a non-empty list of Verilog files.")
    missing = [str(f) for f in files if not f.exists()]
    if missing:
        raise FileNotFoundError(f"Missing Verilog files: {missing}")

    use_glbl = bool(args.get("use_glbl", False))
    dump_wdb = bool(args.get("dump_wdb", False))
    timeout_sec = int(args.get("timeout_sec", 300))
    env = build_env(cfg, "vivado")

    xvlog_cmd = [xvlog_exe, "-work", "work"]
    for inc in args.get("include_dirs", []) or []:
        inc_p = Path(inc)
        if not inc_p.is_absolute():
            inc_p = work_dir / inc_p
        xvlog_cmd.extend(["-i", str(inc_p.resolve())])
    for d in args.get("defines", []) or []:
        xvlog_cmd.extend(["-d", str(d)])
    if use_glbl and cfg["vivado"].get("glbl") and os.path.isfile(cfg["vivado"]["glbl"]):
        xvlog_cmd.append(cfg["vivado"]["glbl"])
    xvlog_cmd.extend([str(f) for f in files])

    r1 = run_subprocess(xvlog_cmd, work_dir, env, timeout_sec=timeout_sec)
    p1 = parse_vivado_log(r1["output"])
    if r1["returncode"] != 0 or r1["timed_out"]:
        return {
            "passed": False,
            "stage_failed": "xvlog",
            "elapsed_sec": r1["elapsed_sec"],
            **p1,
            "output_tail": tail_lines(r1["output"], max_lines=50),
        }

    snap = f"{top_module}_snap"
    xelab_cmd = [xelab_exe, "-debug", "typical", "-top", top_module]
    if use_glbl:
        xelab_cmd.extend(["glbl", "-L", "unisims_ver", "-L", "xpm"])
    xelab_cmd.extend(["-snapshot", snap])

    r2 = run_subprocess(xelab_cmd, work_dir, env, timeout_sec=timeout_sec)
    p2 = parse_vivado_log(r2["output"])
    if r2["returncode"] != 0 or r2["timed_out"]:
        return {
            "passed": False,
            "stage_failed": "xelab",
            "elapsed_sec": round(r1["elapsed_sec"] + r2["elapsed_sec"], 2),
            **p2,
            "output_tail": tail_lines(r2["output"], max_lines=50),
        }

    xsim_cmd = [xsim_exe, snap]
    if dump_wdb:
        tcl_sim = work_dir / f"xsim_{top_module}.tcl"
        tcl_sim.write_text("log_wave -recursive *\nrun all\nquit\n", encoding="utf-8")
        xsim_cmd.extend(["-tclbatch", str(tcl_sim), "-wdb", f"{top_module}.wdb"])
    else:
        xsim_cmd.append("-R")

    r3 = run_subprocess(xsim_cmd, work_dir, env, timeout_sec=timeout_sec)
    p3 = parse_vivado_log(r3["output"])
    log_path = work_dir / f"vivado_xsim_{top_module}.log"
    log_path.write_text(r3["output"], encoding="utf-8", errors="replace")

    markers = [
        line.strip()
        for line in r3["output"].splitlines()
        if re.search(r"\[PASS\]|\[FAIL\]|\[TIMEOUT\]|\$finish", line, re.IGNORECASE)
    ]
    has_fail = any("[FAIL]" in m.upper() or "[TIMEOUT]" in m.upper() for m in markers)
    passed = (r3["returncode"] == 0) and (not r3["timed_out"]) and (p3["error_count"] == 0) and (not has_fail)

    return {
        "passed": passed,
        "returncode": r3["returncode"],
        "timed_out": r3["timed_out"],
        "elapsed_sec": round(r1["elapsed_sec"] + r2["elapsed_sec"] + r3["elapsed_sec"], 2),
        "log_file": str(log_path),
        "sim_markers": markers[:30],
        **p3,
        "output_tail": tail_lines(r3["output"], max_lines=50),
    }


def tool_vivado_run_tcl(cfg: Dict[str, Any], args: Dict[str, Any]) -> Dict[str, Any]:
    vivado_exe = require_exe(cfg, "vivado", "vivado")
    work_dir = ensure_work_dir(args["work_dir"])
    timeout_sec = int(args.get("timeout_sec", 900))
    env = build_env(cfg, "vivado")

    tcl_file_arg = args.get("tcl_file")
    tcl_script = args.get("tcl_script")
    if tcl_file_arg:
        tcl_path = Path(tcl_file_arg)
        if not tcl_path.is_absolute():
            tcl_path = work_dir / tcl_path
        tcl_path = tcl_path.resolve()
        if not tcl_path.exists():
            raise FileNotFoundError(f"Tcl file not found: {tcl_path}")
    elif tcl_script:
        tcl_path = work_dir / "_mcp_vivado_run.tcl"
        tcl_path.write_text(tcl_script, encoding="utf-8")
    else:
        raise ValueError("Provide either 'tcl_file' or 'tcl_script'.")

    log_path = work_dir / "vivado_batch.log"
    cmd = [
        vivado_exe,
        "-mode", "batch",
        "-notrace",
        "-nojournal",
        "-log", str(log_path),
        "-source", str(tcl_path),
    ]
    tcl_args = args.get("tcl_args") or []
    if tcl_args:
        cmd.append("-tclargs")
        cmd.extend([str(a) for a in tcl_args])

    res = run_subprocess(cmd, work_dir, env, timeout_sec=timeout_sec)
    log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else res["output"]
    parsed = parse_vivado_log(log_text)

    return {
        "passed": (res["returncode"] == 0) and (not res["timed_out"]) and (parsed["error_count"] == 0),
        "returncode": res["returncode"],
        "timed_out": res["timed_out"],
        "elapsed_sec": res["elapsed_sec"],
        "tcl_file": str(tcl_path),
        "log_file": str(log_path),
        **parsed,
        "output_tail": tail_lines(log_text, max_lines=50),
    }


def tool_vivado_quick_flow(cfg: Dict[str, Any], args: Dict[str, Any]) -> Dict[str, Any]:
    work_dir = ensure_work_dir(args["work_dir"])
    top_module = args["top_module"]
    part = args["part"]
    verilog_files = resolve_files(work_dir, args.get("verilog_files", []))
    xdc_files = resolve_files(work_dir, args.get("xdc_files", []))
    stage = (args.get("stage") or "synth").lower()
    out_dir = (work_dir / (args.get("out_dir") or "build_vivado")).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    timeout_sec = int(args.get("timeout_sec", 1200))

    if not verilog_files:
        raise ValueError("'verilog_files' must be non-empty.")
    missing = [str(f) for f in verilog_files + xdc_files if not f.exists()]
    if missing:
        raise FileNotFoundError(f"Missing files: {missing}")

    tcl_lines = [
        f'set out_dir "{to_tcl_path(str(out_dir))}"',
        "file mkdir $out_dir",
    ]
    for vf in verilog_files:
        tcl_lines.append(f'read_verilog "{to_tcl_path(str(vf))}"')
    for xf in xdc_files:
        tcl_lines.append(f'read_xdc "{to_tcl_path(str(xf))}"')

    inc_dirs = args.get("include_dirs") or []
    inc_opt = ""
    if inc_dirs:
        inc_list = " ".join([
            f'"{to_tcl_path(str((work_dir / d) if not Path(d).is_absolute() else Path(d)))}"'
            for d in inc_dirs
        ])
        inc_opt = f" -include_dirs [list {inc_list}]"

    tcl_lines.extend([
        f'synth_design -top "{top_module}" -part "{part}"{inc_opt}',
        'write_checkpoint -force "$out_dir/post_synth.dcp"',
        'report_utilization -file "$out_dir/post_synth_util.rpt"',
        'report_timing_summary -file "$out_dir/post_synth_timing.rpt"',
    ])

    if stage in ("impl", "bitstream"):
        tcl_lines.extend([
            "opt_design",
            "place_design",
            "phys_opt_design",
            "route_design",
            'write_checkpoint -force "$out_dir/post_route.dcp"',
            'report_utilization -file "$out_dir/post_route_util.rpt"',
            'report_timing_summary -delay_type min_max -report_unconstrained -max_paths 10 -file "$out_dir/post_route_timing.rpt"',
            'report_cdc -details -file "$out_dir/post_route_cdc.rpt"',
            'report_methodology -file "$out_dir/post_route_methodology.rpt"',
        ])
    if stage == "bitstream":
        tcl_lines.append(f'write_bitstream -force "$out_dir/{top_module}.bit"')

    tcl_path = out_dir / f"flow_{top_module}_{stage}.tcl"
    tcl_path.write_text("\n".join(tcl_lines) + "\n", encoding="utf-8")

    run_res = tool_vivado_run_tcl(cfg, {
        "work_dir": str(work_dir),
        "tcl_file": str(tcl_path),
        "timeout_sec": timeout_sec,
    })

    timing_rpt = out_dir / ("post_route_timing.rpt" if stage in ("impl", "bitstream") else "post_synth_timing.rpt")
    util_rpt = out_dir / ("post_route_util.rpt" if stage in ("impl", "bitstream") else "post_synth_util.rpt")

    run_res["stage"] = stage
    run_res["out_dir"] = str(out_dir)
    run_res["timing"] = parse_vivado_timing_report(timing_rpt)
    run_res["utilization"] = parse_vivado_util_report(util_rpt)
    return run_res


def tool_diamond_run_tcl(cfg: Dict[str, Any], args: Dict[str, Any]) -> Dict[str, Any]:
    pnmainc_exe = require_exe(cfg, "diamond", "pnmainc")
    work_dir = ensure_work_dir(args["work_dir"])
    timeout_sec = int(args.get("timeout_sec", 900))
    env = build_env(cfg, "diamond")

    tcl_file_arg = args.get("tcl_file")
    tcl_script = args.get("tcl_script")
    if tcl_file_arg:
        tcl_path = Path(tcl_file_arg)
        if not tcl_path.is_absolute():
            tcl_path = work_dir / tcl_path
        tcl_path = tcl_path.resolve()
        if not tcl_path.exists():
            raise FileNotFoundError(f"Tcl file not found: {tcl_path}")
    elif tcl_script:
        body = tcl_script.rstrip()
        if not re.search(r"(?m)^\s*exit\b", body):
            body += "\nexit\n"
        tcl_path = work_dir / "_mcp_diamond_run.tcl"
        tcl_path.write_text(body, encoding="utf-8")
    else:
        raise ValueError("Provide either 'tcl_file' or 'tcl_script'.")

    cmd = [pnmainc_exe, str(tcl_path)]
    res = run_subprocess(cmd, work_dir, env, timeout_sec=timeout_sec)
    log_path = work_dir / "diamond_batch.log"
    log_path.write_text(res["output"], encoding="utf-8", errors="replace")

    errors = [
        line.strip()
        for line in res["output"].splitlines()
        if re.search(r"(^ERROR\b|^@E:|Done:\s*error\s+code\s+[1-9]|failed\.)", line.strip(), re.IGNORECASE)
    ]
    warnings = [
        line.strip()
        for line in res["output"].splitlines()
        if re.search(r"(^WARNING\b|^@W:)", line.strip(), re.IGNORECASE)
    ]

    return {
        "passed": (res["returncode"] == 0) and (not res["timed_out"]) and (len(errors) == 0),
        "returncode": res["returncode"],
        "timed_out": res["timed_out"],
        "elapsed_sec": res["elapsed_sec"],
        "tcl_file": str(tcl_path),
        "log_file": str(log_path),
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors[:40],
        "warnings_sample": warnings[:25],
        "output_tail": tail_lines(res["output"], max_lines=50),
    }


def tool_diamond_build(cfg: Dict[str, Any], args: Dict[str, Any]) -> Dict[str, Any]:
    work_dir = ensure_work_dir(args["work_dir"])
    impl_name = args.get("impl_name") or "impl1"
    stage = (args.get("stage") or "synthesis").lower()
    timeout_sec = int(args.get("timeout_sec", 1200))

    ldf_file = args.get("ldf_file")
    tcl_lines: List[str] = []

    if ldf_file:
        ldf_path = Path(ldf_file)
        if not ldf_path.is_absolute():
            ldf_path = work_dir / ldf_path
        ldf_path = ldf_path.resolve()
        if not ldf_path.exists():
            raise FileNotFoundError(f"Diamond .ldf project not found: {ldf_path}")
        tcl_lines.append(f'prj_project open "{to_tcl_path(str(ldf_path))}"')
        impl_dir = ldf_path.parent / impl_name
    else:
        project_name = args.get("project_name")
        device = args.get("device")
        synthesis_tool = (args.get("synthesis_tool") or "synplify").lower()
        top_module = args.get("top_module")
        verilog_files = resolve_files(work_dir, args.get("verilog_files", []))
        if not project_name or not device:
            raise ValueError("When 'ldf_file' is not given, 'project_name' and 'device' are required.")
        if not verilog_files:
            raise ValueError("'verilog_files' must be non-empty when creating a new Diamond project.")
        missing = [str(f) for f in verilog_files if not f.exists()]
        if missing:
            raise FileNotFoundError(f"Missing Verilog files: {missing}")

        lpf_opt = ""
        if args.get("lpf_file"):
            lpf_p = resolve_files(work_dir, [args["lpf_file"]])[0]
            if not lpf_p.exists():
                raise FileNotFoundError(f"LPF file not found: {lpf_p}")
            lpf_opt = f' -lpf "{to_tcl_path(str(lpf_p))}"'

        ldf_path = work_dir / f"{project_name}.ldf"
        if ldf_path.exists():
            tcl_lines.append(f'prj_project open "{to_tcl_path(str(ldf_path))}"')
        else:
            tcl_lines.append(
                f'prj_project new -name "{project_name}" -impl "{impl_name}" '
                f'-dev "{device}" -synthesis "{synthesis_tool}"{lpf_opt}'
            )
            for vf in verilog_files:
                tcl_lines.append(f'prj_src add "{to_tcl_path(str(vf))}"')
            if args.get("fdc_or_ldc_file"):
                cf = resolve_files(work_dir, [args["fdc_or_ldc_file"]])[0]
                if not cf.exists():
                    raise FileNotFoundError(f"Constraint file not found: {cf}")
                tcl_lines.append(f'prj_src add "{to_tcl_path(str(cf))}"')
            if top_module:
                tcl_lines.append(f'prj_impl option top "{top_module}"')
        impl_dir = work_dir / impl_name

    tcl_lines.append(f'prj_run Synthesis -impl "{impl_name}" -forceOne')
    if stage in ("map", "par", "bitgen"):
        tcl_lines.append(f'prj_run Translate -impl "{impl_name}"')
        tcl_lines.append(f'prj_run Map -impl "{impl_name}"')
    if stage in ("par", "bitgen"):
        tcl_lines.append(f'prj_run PAR -impl "{impl_name}"')
    if stage == "bitgen":
        tcl_lines.append(f'prj_run Export -impl "{impl_name}" -task Bitgen')

    tcl_lines.extend([
        "prj_project save",
        "prj_project close",
        "exit",
    ])

    tcl_path = work_dir / f"_mcp_diamond_build_{stage}.tcl"
    tcl_path.write_text("\n".join(tcl_lines) + "\n", encoding="utf-8")

    run_res = tool_diamond_run_tcl(cfg, {
        "work_dir": str(work_dir),
        "tcl_file": str(tcl_path),
        "timeout_sec": timeout_sec,
    })

    report_summary = parse_diamond_impl_dir(impl_dir)
    run_res["stage"] = stage
    run_res["impl_summary"] = report_summary
    if report_summary.get("error_count", 0) > 0:
        run_res["passed"] = False
    return run_res


def tool_eda_parse_reports(_cfg: Dict[str, Any], args: Dict[str, Any]) -> Dict[str, Any]:
    target = Path(args["path"]).expanduser().resolve()
    engine = (args.get("engine") or "auto").lower()
    if not target.exists():
        raise FileNotFoundError(f"Path not found: {target}")

    if engine == "auto":
        if target.is_dir():
            if list(target.glob("*.srr")) or list(target.glob("*.mrp")) or list(target.glob("*.twr")):
                engine = "diamond"
            else:
                engine = "vivado"
        else:
            ext = target.suffix.lower()
            if ext in (".srr", ".mrp", ".par", ".twr"):
                engine = "diamond"
            else:
                engine = "vivado"

    if engine == "diamond":
        impl_dir = target if target.is_dir() else target.parent
        return {"engine": "diamond", **parse_diamond_impl_dir(impl_dir)}

    out: Dict[str, Any] = {"engine": "vivado", "target": str(target)}
    if target.is_dir():
        for name in ("post_route_timing.rpt", "post_synth_timing.rpt"):
            p = target / name
            if p.exists():
                out["timing"] = parse_vivado_timing_report(p)
                break
        for name in ("post_route_util.rpt", "post_synth_util.rpt"):
            p = target / name
            if p.exists():
                out["utilization"] = parse_vivado_util_report(p)
                break
        for log_p in sorted(target.glob("*.log")):
            out["log_summary"] = parse_vivado_log(log_p.read_text(encoding="utf-8", errors="replace"))
            break
    else:
        txt = target.read_text(encoding="utf-8", errors="replace")
        if "WNS(ns)" in txt:
            out["timing"] = parse_vivado_timing_report(target)
        elif "Slice LUTs" in txt or "CLB LUTs" in txt:
            out["utilization"] = parse_vivado_util_report(target)
        else:
            out["log_summary"] = parse_vivado_log(txt)
    return out


# ============================================================================
# MCP Tool Catalogue
# ============================================================================

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "eda_toolchain_info",
        "description": "Auto-detect or inspect local ModelSim/Questa, AMD/Xilinx Vivado, and Lattice Diamond installations, executable paths, licenses, and simulation libraries.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "rescan": {
                    "type": "boolean",
                    "description": "Force re-scanning the machine for EDA installations and refresh cached eda_config.json (default false).",
                }
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "modelsim_lint",
        "description": "Compile and lint Verilog RTL using local ModelSim/Questa (vlog -vlog01compat -lint by default) to catch strict Verilog-2001 violations, syntax errors, and lint warnings quickly.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "work_dir": {"type": "string", "description": "Working directory where work library and logs will be placed."},
                "files": {"type": "array", "items": {"type": "string"}, "description": "List of Verilog (.v) files to compile and lint."},
                "include_dirs": {"type": "array", "items": {"type": "string"}, "description": "Optional include directories (+incdir+)."},
                "defines": {"type": "array", "items": {"type": "string"}, "description": "Optional macro defines (e.g. ['SIM=1'])."},
                "strict_2001": {"type": "boolean", "description": "Enforce strict IEEE 1364-2001 via -vlog01compat (default true)."},
                "lib_name": {"type": "string", "description": "Target library name (default 'work')."},
                "extra_args": {"type": "array", "items": {"type": "string"}, "description": "Additional vlog flags."},
                "timeout_sec": {"type": "integer", "description": "Timeout in seconds (default 120)."},
            },
            "required": ["work_dir", "files"],
        },
    },
    {
        "name": "modelsim_sim",
        "description": "Compile (optional) and simulate a Verilog testbench with local ModelSim/Questa (vsim -batch headless or GUI wave view). Supports Lattice ECP3/ECP5/MachXO and Xilinx glbl simulation libraries.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "work_dir": {"type": "string", "description": "Working directory for simulation."},
                "top_module": {"type": "string", "description": "Top-level testbench module name."},
                "files": {"type": "array", "items": {"type": "string"}, "description": "Optional Verilog files to compile before simulating."},
                "include_dirs": {"type": "array", "items": {"type": "string"}},
                "defines": {"type": "array", "items": {"type": "string"}},
                "strict_2001": {"type": "boolean", "description": "Use -vlog01compat when compiling (default true)."},
                "vendor_sim_lib": {
                    "type": "string",
                    "enum": ["none", "ecp3", "ecp5u", "machxo2", "machxo3l", "xilinx_glbl"],
                    "description": "Optional vendor primitive simulation library to include.",
                },
                "sim_time": {"type": "string", "description": "'all' (default) or explicit duration like '20us'."},
                "plusargs": {"type": "array", "items": {"type": "string"}},
                "dump_wlf": {"type": "boolean", "description": "Write ModelSim .wlf waveform database."},
                "gui": {"type": "boolean", "description": "Launch interactive ModelSim GUI with wave window instead of batch mode (default false)."},
                "timeout_sec": {"type": "integer", "description": "Timeout in seconds (default 180)."},
            },
            "required": ["work_dir", "top_module"],
        },
    },
    {
        "name": "vivado_xsim",
        "description": "Run native AMD/Xilinx Vivado simulation flow (xvlog -> xelab -> xsim) in headless batch mode.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "work_dir": {"type": "string"},
                "top_module": {"type": "string"},
                "files": {"type": "array", "items": {"type": "string"}},
                "include_dirs": {"type": "array", "items": {"type": "string"}},
                "defines": {"type": "array", "items": {"type": "string"}},
                "use_glbl": {"type": "boolean", "description": "Include Xilinx glbl + unisims_ver/xpm libs for primitive simulation."},
                "dump_wdb": {"type": "boolean", "description": "Save Vivado .wdb waveform database."},
                "timeout_sec": {"type": "integer", "description": "Timeout in seconds (default 300)."},
            },
            "required": ["work_dir", "top_module", "files"],
        },
    },
    {
        "name": "vivado_run_tcl",
        "description": "Execute a Vivado batch Tcl script (for .xpr projects, Zynq Block Designs, synthesis, implementation, or custom queries) and return parsed errors/warnings.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "work_dir": {"type": "string"},
                "tcl_file": {"type": "string", "description": "Path to existing Tcl script."},
                "tcl_script": {"type": "string", "description": "Inline Tcl script content (if tcl_file is omitted)."},
                "tcl_args": {"type": "array", "items": {"type": "string"}},
                "timeout_sec": {"type": "integer", "description": "Timeout in seconds (default 900)."},
            },
            "required": ["work_dir"],
        },
    },
    {
        "name": "vivado_quick_flow",
        "description": "Run a Vivado Non-Project FPGA build (synth, impl, or bitstream) directly from Verilog-2001 sources and XDC constraints, returning parsed WNS/TNS/WHS timing and LUT/FF/BRAM/DSP utilization.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "work_dir": {"type": "string"},
                "top_module": {"type": "string"},
                "part": {"type": "string", "description": "Target Xilinx part, e.g. 'xc7z020clg400-2' or 'xc7a35tfgg484-2'."},
                "verilog_files": {"type": "array", "items": {"type": "string"}},
                "xdc_files": {"type": "array", "items": {"type": "string"}},
                "include_dirs": {"type": "array", "items": {"type": "string"}},
                "stage": {"type": "string", "enum": ["synth", "impl", "bitstream"], "description": "Target flow stage (default 'synth')."},
                "out_dir": {"type": "string", "description": "Output directory relative to work_dir (default 'build_vivado')."},
                "timeout_sec": {"type": "integer", "description": "Timeout in seconds (default 1200)."},
            },
            "required": ["work_dir", "top_module", "part", "verilog_files"],
        },
    },
    {
        "name": "diamond_run_tcl",
        "description": "Execute a Lattice Diamond Tcl script headlessly via pnmainc/diamondc and return structured errors/warnings/output.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "work_dir": {"type": "string"},
                "tcl_file": {"type": "string", "description": "Path to existing Diamond Tcl script."},
                "tcl_script": {"type": "string", "description": "Inline Diamond Tcl script (auto-appends exit if missing)."},
                "timeout_sec": {"type": "integer", "description": "Timeout in seconds (default 900)."},
            },
            "required": ["work_dir"],
        },
    },
    {
        "name": "diamond_build",
        "description": "Create or open a Lattice Diamond project (ECP3 / ECP5 / MachXO2/3) and run synthesis, map, par, or bitgen via pnmainc/diamondc, automatically parsing .srr/.mrp/.par/.twr reports.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "work_dir": {"type": "string"},
                "ldf_file": {"type": "string", "description": "Existing .ldf project file to open (omit to create a new project)."},
                "project_name": {"type": "string", "description": "Project name when creating a new project."},
                "device": {"type": "string", "description": "Exact Lattice part, e.g. 'LFE3-35EA-8FN484C' or 'LFE5U-25F-6BG381C'."},
                "synthesis_tool": {"type": "string", "enum": ["synplify", "lse"], "description": "Synthesis tool (default 'synplify', required for ECP3)."},
                "top_module": {"type": "string"},
                "verilog_files": {"type": "array", "items": {"type": "string"}},
                "lpf_file": {"type": "string"},
                "fdc_or_ldc_file": {"type": "string"},
                "impl_name": {"type": "string", "description": "Implementation name (default 'impl1')."},
                "stage": {"type": "string", "enum": ["synthesis", "map", "par", "bitgen"], "description": "Target build stage (default 'synthesis')."},
                "timeout_sec": {"type": "integer", "description": "Timeout in seconds (default 1200)."},
            },
            "required": ["work_dir"],
        },
    },
    {
        "name": "eda_parse_reports",
        "description": "Parse existing Vivado (.rpt/.log) or Lattice Diamond (impl dir / .srr/.mrp/.par/.twr) reports into concise timing, utilization, and error summaries.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path to report file or build/impl directory."},
                "engine": {"type": "string", "enum": ["auto", "vivado", "diamond"], "description": "Report engine (default 'auto')."},
            },
            "required": ["path"],
        },
    },
]

TOOL_HANDLERS = {
    "eda_toolchain_info": tool_eda_toolchain_info,
    "modelsim_lint": tool_modelsim_lint,
    "modelsim_sim": tool_modelsim_sim,
    "vivado_xsim": tool_vivado_xsim,
    "vivado_run_tcl": tool_vivado_run_tcl,
    "vivado_quick_flow": tool_vivado_quick_flow,
    "diamond_run_tcl": tool_diamond_run_tcl,
    "diamond_build": tool_diamond_build,
    "eda_parse_reports": tool_eda_parse_reports,
}


# ============================================================================
# Stdio JSON-RPC 2.0 MCP Transport Loop
# ============================================================================

def send_json(obj: Dict[str, Any]) -> None:
    line = json.dumps(obj, ensure_ascii=False) + "\n"
    sys.stdout.buffer.write(line.encode("utf-8"))
    sys.stdout.buffer.flush()


def handle_request(cfg: Dict[str, Any], req: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    method = req.get("method")
    req_id = req.get("id")
    params = req.get("params") or {}

    if req_id is None:
        return None

    if method == "initialize":
        client_ver = params.get("protocolVersion") or DEFAULT_PROTOCOL_VERSION
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": client_ver,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}

    if method == "resources/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"resources": []}}

    if method == "prompts/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"prompts": []}}

    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        handler = TOOL_HANDLERS.get(name)
        if not handler:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": f"Unknown tool: {name}"},
            }
        try:
            result = handler(cfg, arguments)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [
                        {"type": "text", "text": json.dumps(result, ensure_ascii=False, indent=2)}
                    ],
                    "isError": False,
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [
                        {"type": "text", "text": json.dumps({"error": str(exc)}, ensure_ascii=False)}
                    ],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> None:
    cfg = load_config(force_rescan=False)
    for raw_line in sys.stdin.buffer:
        line = raw_line.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            send_json({
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            })
            continue

        if isinstance(req, dict):
            resp = handle_request(cfg, req)
            if resp is not None:
                send_json(resp)


if __name__ == "__main__":
    main()
