import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pi_utils.ssh import get_ssh_client

def main():
    print("Connecting to Pi to fix touchscreen.service path...")
    client = get_ssh_client()
    
    # Read the current system service
    cmd = "cat /etc/systemd/system/touchscreen.service"
    stdin, stdout, stderr = client.exec_command(cmd)
    service_content = stdout.read().decode('utf-8').strip()
    
    if not service_content:
        print("Could not read /etc/systemd/system/touchscreen.service!")
        return
        
    # Replace the working directory
    old_dir = "WorkingDirectory=/home/carson/touch_ui/touchscreen"
    new_dir = "WorkingDirectory=/home/carson/refactored_rover/pi4b/touchscreen"
    
    if old_dir in service_content:
        service_content = service_content.replace(old_dir, new_dir)
        print("Path replaced in systemd file.")
    else:
        print("Old WorkingDirectory not found, maybe it's already updated?")
        if new_dir not in service_content:
            # Let's just force replace any WorkingDirectory
            import re
            service_content = re.sub(r"WorkingDirectory=.*", new_dir, service_content)
    
    # Upload the new service file
    sftp = client.open_sftp()
    with sftp.file('/tmp/touchscreen.service', 'w') as f:
        f.write(service_content)
    sftp.close()
    
    # Apply
    print("Applying updated touchscreen.service...")
    client.exec_command("sudo mv /tmp/touchscreen.service /etc/systemd/system/touchscreen.service")
    client.exec_command("sudo systemctl daemon-reload")
    client.exec_command("sudo systemctl restart touchscreen.service")
    client.exec_command("systemctl --user restart touchscreen.service")
    
    print("Touchscreen services restarted!")
    client.close()

if __name__ == "__main__":
    main()
