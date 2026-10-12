import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pi_utils.ssh import get_ssh_client

def main():
    print("Waiting for Pi to boot (15 seconds)...")
    time.sleep(15)
    
    print("Connecting to Pi to check services...")
    client = get_ssh_client()
    
    cmd = "journalctl -u joycon-service.service -u app-manager.service -u backend.service -n 50 --no-pager"
    stdin, stdout, stderr = client.exec_command(cmd)
    
    print("\n--- SERVICE LOGS ---")
    print(stdout.read().decode().strip())
    
    client.close()

if __name__ == "__main__":
    main()
