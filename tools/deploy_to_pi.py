#!/usr/bin/env python3
"""
deploy_to_pi.py - CLI for Pi 4B Deployment

This is a thin wrapper CLI. The underlying logic has been modularized into `pi_utils`.
"""

import argparse
import json
import sys
import os

# Add the tools directory to sys.path to ensure absolute imports from pi_utils work
# regardless of where this script is called from.
TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

from pi_utils.ssh import check_ssh_health, execute_remote_command
from pi_utils.deploy import deploy_files

def main():
    parser = argparse.ArgumentParser(description="Deploy repository code to Pi 4B over SFTP")
    parser.add_argument("--check", action="store_true", help="Perform SSH health check and diagnosis on Pi 4B")
    parser.add_argument("--node", default="pi4b", help="Target node alias in network_config.json")
    parser.add_argument("--files", nargs="+", help="Specific files or directories to deploy")
    parser.add_argument("--all-pi4b", action="store_true", help="Deploy all files in pi4b/ directory")
    parser.add_argument("--restart", default="backend", help="Service to restart ('backend', 'touchscreen', 'touch_ui', 'none')")
    parser.add_argument("--cmd", help="Execute an arbitrary remote command on the Pi 4B")
    parser.add_argument("--no-verify", action="store_true", help="Skip remote MD5 verification")

    args = parser.parse_args()

    if args.check:
        res = check_ssh_health(node=args.node)
        print(json.dumps(res, indent=2))
        sys.exit(0 if res.get("status") == "success" else 1)

    if args.cmd:
        res = execute_remote_command(args.cmd, node=args.node)
        print(json.dumps(res, indent=2))
        sys.exit(0 if res.get("status") == "success" else 1)

    files_to_deploy = []
    if args.all_pi4b:
        files_to_deploy.append("pi4b")
    if args.files:
        files_to_deploy.extend(args.files)

    if not files_to_deploy:
        print("Error: No files specified. Use --check, --cmd, --files <paths>, or --all-pi4b", file=sys.stderr)
        sys.exit(1)

    try:
        res = deploy_files(
            files_or_dirs=files_to_deploy,
            node=args.node,
            restart_service=args.restart,
            verify_md5=not args.no_verify
        )
        print(json.dumps(res, indent=2))
        sys.exit(0 if res.get("status") == "success" else 1)
    except Exception as e:
        print(json.dumps({"status": "error", "error": str(e)}, indent=2), file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()
