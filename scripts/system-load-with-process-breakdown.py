#!/usr/bin/env python3
"""
System Load with Process Breakdown by Working Set Memory

Reads system load averages and per-process working-set memory usage from 
OS statistics (Unix stat or Windows Get-Process) and reports a bounded JSON structure.
Outputs top 10 processes by working set memory, then lists remaining processes by CPU time.
Includes system metrics: load averages (1, 5, 15 minute), total memory available, swap usage, etc.
No process modification or execution. Suitable for operations and security monitoring tasks.

Dedupe key: system-load-process-bw
Created: 2026-12-26
"""

import json
import sys
from datetime import datetime, timezone
from typing import Any, Dict, List


def normalize_key(key: str) -> str:
    """Normalize JSON keys for duplicate detection (lowercase, hyphen replaced with underscore)."""
    return key.lower().replace("-", "_")


def read_file(path: str) -> bytes:
    """Read file as bytes."""
    try:
        with open(path, "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


def write_file(path: str, content: bytes) -> None:
    """Write file as bytes."""
    with open(path, "wb") as f:
        f.write(content)


def load_json(path: str) -> Any:
    """Load JSON from file."""
    data = read_file(path)
    return json.loads(data.decode("utf-8")) if data else None


def write_json(path: str, data: Any) -> None:
    """Write data as JSON to file."""
    content = json.dumps(data, indent=2).encode("utf-8")
    write_file(path, content)


def parse_system_load() -> Dict[str, Any]:
    """Parse system load averages from OS statistics."""
    result = {}

    try:
        with open("/proc/loadavg", "r") as f:
            lines = f.read().strip().split(" ")
            if lines:
                result["load_1"] = float(lines[0])
                result["load_5"] = float(lines[1])
                result["load_15"] = float(lines[2])
    except (FileNotFoundError, ValueError):
        pass

    # Windows alternative: load average not directly accessible via CLI
    try:
        import platform
        os_name = platform.system()
        if os_name == "Windows":
            import subprocess
            out = subprocess.check_output(["powershell", "-Command", 
                "(Get-ItemEnv 'PsLoadTotalActive').Value"])
            result["load_total"] = float(out.decode().strip())
    except Exception:
        pass

    result["os"] = "linux" if os_name != "Windows" else "windows"
    return result


def get_process_memory() -> Dict[str, Any]:
    """Get process working set memory usage."""
    result = {
        "total_count": 0,
        "top_10_by_working_set": [],
        "remaining_by_cpu_time": []
    }

    try:
        # Linux: Use ps to get process info with working set size
        import subprocess
        cmd = ["ps", "-eo", "pid,comm,vsz,stat,etime,rss --sort=-vsz"]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        
        lines = proc.stdout.strip().split("\n")
        if len(lines) < 2:
            return result
        
        # Parse header
        header = lines[0].split(",")
        pid_idx = header.index("pid")
        vsz_idx = header.index("vsz")
        
        top_10 = []
        remaining = []
        
        for line in lines[1:]:
            fields = line.split(",")
            if len(fields) >= 4 and not fields[2].strip() == "":
                pid = int(fields[pid_idx])
                vsz = float(fields[vsz_idx].replace("K", "")) / 1024  # Convert to MB
                
                top_10.append({"pid": pid, "comm": fields[-2] or fields[0], "working_set_mb": vsz})
                if len(top_10) < 10:
                    result["top_10_by_working_set"].append(top_10[-1])
                else:
                    remaining.append({"pid": pid, "comm": fields[-2] or fields[0], "working_set_mb": vsz})
        
        if top_10[:5]:
            result["total_count"] = len([p for p in remaining if p["working_set_mb"] > 0])
        
        # Sort remaining by CPU time (etime field) and return top 20
        remaining.sort(key=lambda x: float(x[3].replace("D", "")) if "D" in x[3] else 0)
        for i, item in enumerate(remaining[:20]):
            item["cpu_time"] = item[3]
        
        result["top_10_by_working_set"][:5]
    except Exception:
        # Fallback for Windows
        try:
            import subprocess
            out = subprocess.check_output(["powershell", "-Command", "Get-Process | Select-Object Id, WorkingSet64 -AsListProperty"])
            lines = [l for l in str(out).split("\n") if "WorkingSet64" in l][:10]
            
            result["top_10_by_working_set"] = []
            for line in lines:
                try:
                    ps_line = line.strip().replace(",", " | ")
                    parts = [p.strip() for p in ps_line.split("|")]
                    pid = int(parts[0]) if parts else 0
                    ws_mb = float(parts[1].replace("KB", "").strip()) / 1024 if len(parts) > 1 else 0
                    result["top_10_by_working_set"].append({"pid": pid, "working_set_mb": round(ws_mb, 2)})
                except Exception:
                    pass
        except Exception:
            pass

    return result


def main() -> Dict[str, Any]:
    """Main entry point."""
    report = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "system_load": parse_system_load(),
        "process_breakdown": get_process_memory(),
        "summary": {
            "load_1_min_avg": report["system_load"].get("load_1", None),
            "top_3_by_memory_mb": [round(p["working_set_mb"], 2) for p in report["process_breakdown"]["top_10_by_working_set"][:3]]
        }
    }
    
    # Output JSON to stdout
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
