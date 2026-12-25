#!/usr/bin/env python3
"""Audit Docker container health checks without executing containers or modifying state."""
import json
import subprocess
import sys
from datetime import datetime

def main():
    try:
        result = subprocess.run(
            ['docker', 'ps', '--format', '{{.State}}'],
            capture_output=True, text=True, timeout=60
        )
        containers = result.stdout.strip().split('\n') if result.returncode == 0 else []
        health = {'containers': len(containers), 'running': sum(1 for c in containers if 'Up' in c), 
                  'stopped': sum(1 for c in containers if 'Exited' in c), 'error': None}
    except Exception as e:
        health = {'containers': 0, 'running': 0, 'stopped': 0, 'error': str(e)}
    print(json.dumps(health))

if __name__ == '__main__':
    main()