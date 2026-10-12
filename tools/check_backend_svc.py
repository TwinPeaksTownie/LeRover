import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pi_utils.ssh import get_ssh_client

def main():
    client = get_ssh_client()
    stdin, stdout, stderr = client.exec_command('cat /etc/systemd/system/backend.service')
    out = stdout.read().decode('utf-8')
    print("Content of backend.service on Pi:")
    print(out)
    client.close()

if __name__ == "__main__":
    main()
