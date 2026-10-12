import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pi_utils.ssh import get_ssh_client

def main():
    client = get_ssh_client()
    stdin, stdout, stderr = client.exec_command('ls /etc/systemd/system/ | grep joycon')
    out = stdout.read().decode('utf-8')
    print("Services containing joycon:")
    print(out)
    
    stdin, stdout, stderr = client.exec_command('sudo systemctl status joycon-service.service --no-pager || true')
    out = stdout.read().decode('utf-8', errors='ignore')
    print("Joycon-service.service:")
    print(out[:500])
    client.close()

if __name__ == "__main__":
    main()
