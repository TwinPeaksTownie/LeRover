import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pi_utils.ssh import get_ssh_client

def main():
    print("Connecting to Pi to fix missing zmq dependency...")
    client = get_ssh_client()
    
    cmd = "sudo apt-get update && sudo apt-get install -y python3-zmq"
    print(f"Executing: {cmd}")
    stdin, stdout, stderr = client.exec_command(cmd)
    
    out = stdout.read().decode().strip()
    err = stderr.read().decode().strip()
    print("STDOUT:", out.encode('ascii', 'ignore').decode('ascii'))
    if err:
        print("STDERR:", err.encode('ascii', 'ignore').decode('ascii'))
        
    print("Restarting services...")
    client.exec_command("sudo systemctl restart joycon-service.service app-manager.service backend.service")
    client.close()

if __name__ == "__main__":
    main()
