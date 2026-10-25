import os
import sys

# Add tools dir to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pi_utils.ssh import get_ssh_client

def run_remote(client, cmd):
    print(f"Executing: {cmd}")
    stdin, stdout, stderr = client.exec_command(cmd)
    out = stdout.read().decode().strip()
    err = stderr.read().decode().strip()
    status = stdout.channel.recv_exit_status()
    if out: print(f"STDOUT: {out.encode('ascii', 'ignore').decode('ascii')}")
    if err: print(f"STDERR: {err.encode('ascii', 'ignore').decode('ascii')}")
    return status, out, err


def main():
    print("Connecting to Pi...")
    client = get_ssh_client()
    
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    services_dir = os.path.join(repo_root, "systemd_services", "systemd")
    
    print(f"Deploying systemd service files from {services_dir}...")
    sftp = client.open_sftp()
    
    for fname in sorted(os.listdir(services_dir)):
        if fname.endswith(".service"):
            local_path = os.path.join(services_dir, fname)
            remote_tmp = f"/tmp/{fname}"
            print(f"  Uploading {fname} -> {remote_tmp}")
            sftp.put(local_path, remote_tmp)
            
    sftp.close()
    
    # Apply services
    run_remote(client, "sudo mv /tmp/*.service /etc/systemd/system/")
    run_remote(client, "sudo systemctl daemon-reload")
    
    # Disable old services if they exist
    run_remote(client, "sudo systemctl stop aux_servo_interface.service touch_ui.service || true")
    run_remote(client, "sudo systemctl disable aux_servo_interface.service touch_ui.service || true")
    
    # Primary services to enable & ensure active
    primary_services = [
        "backend.service",
        "joycon-service.service",
        "touchscreen.service",
        "vosk-server.service"
    ]
    run_remote(client, f"sudo systemctl enable {' '.join(primary_services)}")
    run_remote(client, f"sudo systemctl restart {' '.join(primary_services)}")
    
    print("All systemd services deployed and restarted successfully.")
    client.close()
    
if __name__ == "__main__":
    main()
