import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pi_utils.ssh import get_ssh_client

def main():
    client = get_ssh_client()
    stdin, stdout, stderr = client.exec_command("curl -s http://127.0.0.1:8085/api/motor/telemetry")
    print(stdout.read().decode('utf-8'))
    client.close()

if __name__ == "__main__":
    main()
