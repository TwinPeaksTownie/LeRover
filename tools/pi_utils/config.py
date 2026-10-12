import json
import os
import posixpath
from typing import Dict, Tuple, Any

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CONFIG_PATH = os.path.join(REPO_ROOT, "config", "network_config.json")

def load_deployment_config(node: str = "pi4b") -> Dict[str, Any]:
    """
    Loads deployment configuration strictly using direct bracket indexing.
    Raises KeyError or FileNotFoundError if configuration is missing.
    """
    if not os.path.exists(CONFIG_PATH):
        raise FileNotFoundError(f"Configuration file missing: {CONFIG_PATH}")

    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        config = json.load(f)

    deployment = config["deployment"]
    target_nodes = deployment["target_nodes"]
    if node not in target_nodes:
        raise KeyError(f"Target node '{node}' not found in deployment.target_nodes. Available: {list(target_nodes.keys())}")

    return target_nodes[node]

def resolve_remote_path(rel_or_abs_path: str, node_cfg: Dict[str, Any]) -> Tuple[str, str]:
    """
    Resolves a local workspace path to an absolute local path and target remote path.
    Uses path_mappings from configuration.
    
    Returns:
        (local_abs_path, remote_posix_path)
    """
    if os.path.isabs(rel_or_abs_path):
        local_abs = os.path.abspath(rel_or_abs_path)
        rel_path = os.path.relpath(local_abs, REPO_ROOT).replace("\\", "/")
    else:
        rel_path = rel_or_abs_path.replace("\\", "/").lstrip("/")
        local_abs = os.path.join(REPO_ROOT, rel_path)

    path_mappings = node_cfg["path_mappings"]
    
    first_part = rel_path.split("/")[0]
    if first_part in path_mappings:
        remote_base = path_mappings[first_part]
        sub_path = "/".join(rel_path.split("/")[1:])
        if sub_path:
            remote_path = posixpath.join(remote_base, sub_path)
        else:
            remote_path = remote_base
    else:
        remote_path = posixpath.join(node_cfg["remote_base_dir"], "aux_servo_interface", rel_path)

    return local_abs, remote_path
