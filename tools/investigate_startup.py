import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pi_utils.ssh import get_ssh_client

def main():
    client = get_ssh_client()
    
    services = ["backend.service", "joycon-service.service", "app-manager.service", "touchscreen.service"]
    for svc in services:
        print(f"\n================ {svc} ================")
        cmd = f"journalctl -u {svc} -n 100 --no-pager"
        if svc == "touchscreen.service":
            cmd = f"systemctl --user status touchscreen.service --no-pager || sudo systemctl status touchscreen.service --no-pager"
        stdin, stdout, stderr = client.exec_command(cmd)
        out = stdout.read().decode('utf-8', errors='replace').strip()
        print(out.encode('ascii', 'ignore').decode('ascii'))
        
    client.close()

if __name__ == "__main__":
    main()
