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
    
    print("Fixing backend.service path...")
    backend_service = """[Unit]
Description=Overlander 4 Hardware Daemon
After=network.target

[Service]
Type=simple
User=carson
WorkingDirectory=/home/carson/refactored_rover
ExecStart=/usr/bin/python3 -m pi4b.daemon.main
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
"""
    
    joycon_service = """[Unit]
Description=JoyCon ZMQ Service
After=network.target bluetooth.target

[Service]
Type=simple
User=root
WorkingDirectory=/home/carson/refactored_rover
ExecStart=/usr/bin/python3 pi4b/services/joycon_service/main.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
"""

    app_manager_service = """[Unit]
Description=App Manager ZMQ Daemon
After=network.target joycon-service.service

[Service]
Type=simple
User=carson
WorkingDirectory=/home/carson/refactored_rover
ExecStart=/usr/bin/python3 pi4b/daemon/app_manager.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
"""

    vosk_service = """[Unit]
Description=Resident Vosk Speech Recognition Standby Server
After=network.target

[Service]
Type=simple
User=carson
WorkingDirectory=/home/carson/vosk_server
ExecStart=/usr/bin/python3 /home/carson/vosk_server/server.py
Restart=always
RestartSec=5
TimeoutStartSec=300
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
"""

    # Upload services
    sftp = client.open_sftp()
    
    with sftp.file('/tmp/backend.service', 'w') as f:
        f.write(backend_service)
    with sftp.file('/tmp/joycon-service.service', 'w') as f:
        f.write(joycon_service)
    with sftp.file('/tmp/app-manager.service', 'w') as f:
        f.write(app_manager_service)
    with sftp.file('/tmp/vosk-server.service', 'w') as f:
        f.write(vosk_service)
        
    sftp.close()
    
    # Apply services
    run_remote(client, "sudo mv /tmp/*.service /etc/systemd/system/")
    run_remote(client, "sudo systemctl daemon-reload")
    
    # Disable old services if they exist
    run_remote(client, "sudo systemctl stop aux_servo_interface.service touch_ui.service || true")
    run_remote(client, "sudo systemctl disable aux_servo_interface.service touch_ui.service || true")
    
    # Enable and start new services
    run_remote(client, "sudo systemctl enable joycon-service.service app-manager.service backend.service vosk-server.service")
    run_remote(client, "sudo systemctl restart joycon-service.service app-manager.service backend.service vosk-server.service")
    
    print("Rebooting Pi as requested...")
    run_remote(client, "sudo reboot")
    client.close()
    
if __name__ == "__main__":
    main()
