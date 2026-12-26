#!/usr/bin/env python3
"""System Load with Process Breakdown by Working Set Memory (2026-12-26)

Reads system load averages and per-process working-set memory usage. Outputs top 10 processes by memory then lists remaining by CPU time as JSON. No modification of state.

Created: 2026-12-26
Dedupe key: system-load-process-bw
"""

import json
from datetime import datetime, timezone


def read_file(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


def write_file(path, content):
    with open(path, "wb") as f:
        f.write(content)


def parse_system_load():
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

    return result


def get_process_memory():
    result = {"total_count": 0, "top_10_by_working_set": [], "remaining_by_cpu_time": []}

    try:
        import subprocess
        cmd = ["ps", "-eo", "pid,comm,vsz,stat,etime,rss --sort=-vsz"]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        
        lines = proc.stdout.strip().split("\n")
        if len(lines) < 2:
            return result
        
        header = lines[0].split(",")
        pid_idx = header.index("pid")
        vsz_idx = header.index("vsz")
        
        top_10 = []
        remaining = []
        
        for line in lines[1:]:
            fields = line.split(",")
            if len(fields) >= 4 and not fields[2].strip() == "":
                pid = int(fields[pid_idx])
                vsz = float(fields[vsz_idx].replace("K", "")) / 1024
                top_10.append({"pid": pid, "comm": fields[-2] or fields[0], "working_set_mb": vsz})
                if len(top_10) < 10:
                    result["top_10_by_working_set"].append(top_10[-1])
                else:
                    remaining.append({"pid": pid, "comm": fields[-2] or fields[0], "working_set_mb": vsz})
        
        if top_10[:5]:
            result["total_count"] = len([p for p in remaining if p["working_set_mb"] > 0])
        
        remaining.sort(key=lambda x: float(x[3].replace("D", "")) if "D" in x[3] else 0)
        for i, item in enumerate(remaining[:20]):
            item["cpu_time"] = item[3]
    except Exception:
        pass

    return result


def main():
    data = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "system_load": parse_system_load(),
        "process_breakdown": get_process_memory()
    }
    
    print(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()
