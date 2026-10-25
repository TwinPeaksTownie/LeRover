import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pi_utils.ssh import get_ssh_client

def main():
    client = get_ssh_client()
    stdin, stdout, stderr = client.exec_command('curl -s http://127.0.0.1:8085/openapi.json')
    out = stdout.read().decode('utf-8')
    import json
    try:
        data = json.loads(out)
        print("OpenAPI Paths:")
        for path in data.get("paths", {}).keys():
            print(path)
    except:
        print("Raw:", out)
    client.close()

if __name__ == "__main__":
    main()
