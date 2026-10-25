from typing import Dict, List, Any
import paramiko
from .deployment_loader import load_deployment_config

def restart_services(client: paramiko.SSHClient, node: str, restart_service_arg: str, deployed_files: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Restarts specified services and checks their status and journalctl logs."""
    if not restart_service_arg or restart_service_arg.lower() == "none":
        return []

    node_cfg = load_deployment_config(node)
    svc_map = node_cfg.get("services", {})
    user_services = node_cfg.get("user_services", [])
    ui_file_indicators = node_cfg.get("ui_file_indicators", [])
    ui_auto_restart_services = node_cfg.get("ui_auto_restart_services", [])

    has_ui_files = any(
        any(ind in f["local_file"] for ind in ui_file_indicators)
        for f in deployed_files
    )

    raw_svc = restart_service_arg.strip().lower()
    if raw_svc in ["backend_only", "backend-only"]:
        targets = ["backend"]
    elif raw_svc == "auto" or (raw_svc == "backend" and has_ui_files):
        targets = list(ui_auto_restart_services)
    elif raw_svc == "all":
        targets = list(svc_map.keys())
    else:
        targets = [s.strip() for s in restart_service_arg.split(",") if s.strip()]

    service_results = []
    for tgt in targets:
        tgt_lower = tgt.lower()
        if tgt_lower in svc_map:
            svc_name = str(svc_map[tgt_lower])
        else:
            svc_name = tgt
        if not svc_name.endswith(".service"):
            svc_name = f"{svc_name}.service"

        is_user = (svc_name in user_services or tgt_lower in user_services)
        systemctl_cmd = "systemctl --user" if is_user else "sudo systemctl"
        journal_cmd = "journalctl --user -u" if is_user else "journalctl -u"

        _stdin, stdout, stderr = client.exec_command(f"{systemctl_cmd} restart {svc_name}")
        restart_code = stdout.channel.recv_exit_status()
        restart_err = stderr.read().decode("utf-8").strip()

        _stdin, stdout, _stderr = client.exec_command(f"{systemctl_cmd} is-active {svc_name}")
        is_active = (stdout.read().decode("utf-8").strip() == "active")

        _stdin, stdout, _stderr = client.exec_command(f"{journal_cmd} {svc_name} -n 15 --no-pager")
        journal_snippet = stdout.read().decode("utf-8").strip()

        service_results.append({
            "service": svc_name,
            "scope": "user" if is_user else "system",
            "restart_code": restart_code,
            "restart_stderr": restart_err,
            "is_active": is_active,
            "journal_snippet": journal_snippet
        })

    return service_results
