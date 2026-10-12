import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pi_utils.ssh import get_ssh_client

def main():
    print("Connecting to Pi to issue reboot...")
    client = get_ssh_client()
    try:
        client.exec_command("sudo reboot")
        print("Reboot command issued successfully.")
    except Exception as e:
        print(f"Reboot command sent (socket may have closed expectedly): {e}")
    finally:
        client.close()

if __name__ == "__main__":
    main()
