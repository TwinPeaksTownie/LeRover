import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pi_utils.ssh import get_ssh_client

def main():
    print("Connecting to Pi to restore audio files...")
    client = get_ssh_client()
    
    # Let's search for the old media folder and copy it
    # We will search /home/carson for 'smw_blargg.wav'
    cmd = "find /home/carson -name smw_blargg.wav 2>/dev/null"
    stdin, stdout, stderr = client.exec_command(cmd)
    paths = stdout.read().decode('utf-8').strip().split('\n')
    
    if not paths or not paths[0]:
        print("Could not find the audio files anywhere in /home/carson!")
    else:
        old_blarg_path = paths[0]
        old_audio_dir = os.path.dirname(old_blarg_path)
        print(f"Found old audio directory at: {old_audio_dir}")
        
        # Copy them over to the new repo
        target_dir = "/home/carson/refactored_rover/media/audio"
        print(f"Copying files to {target_dir}...")
        
        client.exec_command(f"mkdir -p {target_dir}")
        client.exec_command(f"cp -r {old_audio_dir}/* {target_dir}/")
        print("Audio files restored!")
        
    client.close()

if __name__ == "__main__":
    main()
