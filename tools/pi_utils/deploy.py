import os
import posixpath
import hashlib
from typing import Dict, List, Optional, Tuple, Any
import paramiko

from .deployment_loader import load_deployment_config, resolve_remote_path, REPO_ROOT
from .ssh import get_ssh_client, sftp_mkdir_p
from .services import restart_services

def compute_local_md5(file_path: str) -> str:
    """Computes MD5 checksum of a local file."""
    hasher = hashlib.md5()
    with open(file_path, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()

def query_remote_md5(client: paramiko.SSHClient, remote_path: str) -> str:
    """Computes MD5 on the remote host via shell command."""
    _stdin, stdout, _stderr = client.exec_command(f"md5sum '{remote_path}' 2>/dev/null || echo 'NOT_FOUND'")
    out = stdout.read().decode("utf-8").strip()
    if not out or "NOT_FOUND" in out:
        return "NOT_FOUND"
    return out.split()[0].lower()

def deploy_files(
    files_or_dirs: List[str],
    node: str = "pi4b",
    restart_service: Optional[str] = "backend",
    verify_md5: bool = True
) -> Dict[str, Any]:
    """
    Deploys a list of files or directories from the repository to the target Pi 4B node.
    Performs SFTP upload, MD5 verification, and optional service restarts.
    """
    node_cfg = load_deployment_config(node)
    
    file_queue: List[Tuple[str, str]] = []
    for item in files_or_dirs:
        local_abs, remote_target = resolve_remote_path(item, node_cfg)
        if not os.path.exists(local_abs):
            raise FileNotFoundError(f"Local source file/directory does not exist: {local_abs}")

        if os.path.isdir(local_abs):
            for root, _dirs, filenames in os.walk(local_abs):
                if "__pycache__" in root or ".git" in root:
                    continue
                for f in filenames:
                    if f.endswith(".pyc") or f.endswith(".swp"):
                        continue
                    full_local = os.path.join(root, f)
                    rel_sub = os.path.relpath(full_local, local_abs).replace("\\", "/")
                    full_remote = posixpath.join(remote_target, rel_sub)
                    file_queue.append((full_local, full_remote))
        else:
            file_queue.append((local_abs, remote_target))

    if not file_queue:
        return {
            "status": "success",
            "message": "No files to deploy",
            "deployed_files": []
        }

    client = get_ssh_client(node)
    sftp = client.open_sftp()

    deployed = []
    has_mismatch = False

    try:
        for local_file, remote_file in file_queue:
            remote_dir = posixpath.dirname(remote_file)
            sftp_mkdir_p(sftp, remote_dir)

            local_md5 = compute_local_md5(local_file)
            sftp.put(local_file, remote_file)

            result_entry = {
                "local_file": os.path.relpath(local_file, REPO_ROOT).replace("\\", "/"),
                "remote_file": remote_file,
                "local_md5": local_md5
            }

            if verify_md5:
                remote_md5 = query_remote_md5(client, remote_file)
                result_entry["remote_md5"] = remote_md5
                match = (local_md5.lower() == remote_md5.lower())
                result_entry["match"] = match
                if not match:
                    has_mismatch = True
            deployed.append(result_entry)

    finally:
        sftp.close()

    service_results = restart_services(client, node, restart_service, deployed)
    client.close()

    service_ok = True
    if service_results:
        service_ok = all(r["is_active"] for r in service_results)

    overall_status = "success" if (not has_mismatch and service_ok) else "warning"

    return {
        "status": overall_status,
        "node": node,
        "file_count": len(deployed),
        "has_mismatch": has_mismatch,
        "deployed_files": deployed,
        "service_restart": service_results[0] if len(service_results) == 1 else service_results,
        "service_restarts": service_results
    }
