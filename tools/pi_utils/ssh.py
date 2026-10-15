import logging
import os
import socket
import time
from typing import Dict, Any

import paramiko

from .deployment_loader import load_deployment_config

logger = logging.getLogger(__name__)

def check_ssh_health(node: str = "pi4b") -> Dict[str, Any]:
    """Diagnoses SSH connectivity to the target node."""
    cfg = load_deployment_config(node)
    host = cfg["host"]
    port = cfg["port"]
    user = cfg["username"]
    key_path = cfg["key_path"]
    connect_timeout = cfg["connect_timeout_sec"]
    banner_timeout = cfg["banner_timeout_sec"]

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(connect_timeout)
    t0 = time.time()
    try:
        sock.connect((host, port))
        tcp_duration = time.time() - t0
    except (socket.timeout, TimeoutError):
        return {
            "status": "error",
            "code": "HOST_UNREACHABLE",
            "message": f"TCP connection to {host}:{port} timed out after {connect_timeout}s.",
            "host": host,
            "port": port
        }
    except ConnectionRefusedError:
        return {
            "status": "error",
            "code": "CONNECTION_REFUSED",
            "message": f"TCP port {port} refused connection on {host}.",
            "host": host,
            "port": port
        }
    except Exception as e:
        return {
            "status": "error",
            "code": "SOCKET_ERROR",
            "message": f"Socket error: {str(e)}",
            "host": host,
            "port": port
        }
    finally:
        sock.close()

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    try:
        client.connect(
            hostname=host,
            port=port,
            username=user,
            key_filename=key_path if os.path.exists(key_path) else None,
            timeout=connect_timeout,
            banner_timeout=banner_timeout,
            allow_agent=True,
            look_for_keys=True
        )
        _stdin, stdout, _stderr = client.exec_command("uname -a", timeout=10)
        uname = stdout.read().decode("utf-8").strip()
        client.close()
        return {
            "status": "success",
            "code": "SUCCESS",
            "message": f"SSH connection verified successfully on {user}@{host}:{port}",
            "host": host,
            "port": port,
            "uname": uname,
            "tcp_latency_sec": round(tcp_duration, 4)
        }
    except paramiko.ssh_exception.SSHException as e:
        err_msg = str(e)
        if "banner" in err_msg.lower():
            return {
                "status": "error",
                "code": "TCP_CONNECTED_USERLAND_FROZEN",
                "message": f"Banner timeout. TCP connected, but SSH banner timed out.",
                "host": host,
                "port": port,
                "raw_error": err_msg
            }
        elif "authentication" in err_msg.lower() or "auth" in err_msg.lower():
            return {
                "status": "error",
                "code": "AUTH_FAILED",
                "message": f"SSH authentication rejected.",
                "host": host,
                "port": port,
                "raw_error": err_msg
            }
        else:
            return {
                "status": "error",
                "code": "SSH_EXCEPTION",
                "message": f"SSH protocol exception: {err_msg}",
                "host": host,
                "port": port,
                "raw_error": err_msg
            }
    except Exception as e:
        return {
            "status": "error",
            "code": "CONNECTION_FAILED",
            "message": f"SSH connection failed: {str(e)}",
            "host": host,
            "port": port,
            "raw_error": str(e)
        }


def get_ssh_client(node: str = "pi4b") -> paramiko.SSHClient:
    """Connects to the target node with retries and backoff."""
    cfg = load_deployment_config(node)
    host = cfg["host"]
    port = cfg["port"]
    user = cfg["username"]
    key_path = cfg["key_path"]
    connect_timeout = cfg["connect_timeout_sec"]
    banner_timeout = cfg["banner_timeout_sec"]
    max_retries = cfg["max_retries"]
    backoff = cfg["retry_backoff_sec"]

    last_err = None
    for attempt in range(1, max_retries + 1):
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            client.connect(
                hostname=host,
                port=port,
                username=user,
                key_filename=key_path if os.path.exists(key_path) else None,
                timeout=connect_timeout,
                banner_timeout=banner_timeout,
                allow_agent=True,
                look_for_keys=True
            )
            return client
        except Exception as e:
            last_err = e
            client.close()
            if attempt < max_retries:
                time.sleep(backoff * attempt)

    raise RuntimeError(f"Failed to connect after {max_retries} attempts: {last_err}")


def execute_remote_command(command: str, node: str = "pi4b", timeout_sec: int = 30) -> Dict[str, Any]:
    """Executes a command over SSH and returns exit code, stdout, and stderr."""
    client = get_ssh_client(node)
    try:
        _stdin, stdout, stderr = client.exec_command(command, timeout=timeout_sec)
        out = stdout.read().decode("utf-8", errors="replace").strip()
        err = stderr.read().decode("utf-8", errors="replace").strip()
        exit_code = stdout.channel.recv_exit_status()
        return {
            "status": "success" if exit_code == 0 else "error",
            "exit_code": exit_code,
            "stdout": out,
            "stderr": err,
            "command": command
        }
    finally:
        client.close()


def sftp_mkdir_p(sftp: paramiko.SFTPClient, remote_dir: str):
    """Recursively creates remote directories via SFTP."""
    parts = remote_dir.replace("\\", "/").strip("/").split("/")
    cur = ""
    for part in parts:
        cur += "/" + part
        try:
            sftp.stat(cur)
        except IOError:
            try:
                sftp.mkdir(cur)
            except IOError as err:
                logger.debug("SFTP mkdir '%s' notice: %s", cur, err)
