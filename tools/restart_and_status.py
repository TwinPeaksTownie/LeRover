import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pi_utils.ssh import get_ssh_client

def main():
    client = get_ssh_client()
    
    # Restart the services
    print("Restarting services...")
    client.exec_command("sudo systemctl restart joycon-service.service app-manager.service backend.service")
    
    # Check status
    print("Checking status...")
    cmd = "sudo systemctl status joycon-service.service app-manager.service backend.service --no-pager"
    stdin, stdout, stderr = client.exec_command(cmd)
    
    print("\n--- SERVICE STATUS ---")
    out = stdout.read().decode('utf-8', errors='replace').strip()
    print(out.encode('ascii', 'ignore').decode('ascii'))
    
    client.close()

if __name__ == "__main__":
    main()
