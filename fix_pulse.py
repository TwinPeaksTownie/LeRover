import os
import re

main_path = r'I:\refactored_rover\pi4b\daemon\main.py'
with open(main_path, 'r', encoding='utf-8') as f:
    text = f.read()

replacement = '''
    try:
        blarg_path = "/home/carson/aux_servo_interface/assets/sounds/smw_blargg.wav"
        logging.info(f"Playing startup sound: {blarg_path}")
        
        env = dict(os.environ)
        env["XDG_RUNTIME_DIR"] = "/run/user/1000"
        env["PULSE_SERVER"] = "unix:/run/user/1000/pulse/native"
        
        subprocess.Popen(["paplay", "--latency-msec=20", blarg_path], env=env)
    except Exception as e:
        logging.error(f"Failed to play startup sound: {e}")
'''
text = re.sub(r'try:\s+blarg_path =.*?except Exception as e:\s+logging.error\(f"Failed to play startup sound: \{e\}"\)', replacement.strip(), text, flags=re.DOTALL)

with open(main_path, 'w', encoding='utf-8') as f:
    f.write(text)

media_path = r'I:\refactored_rover\pi4b\daemon\routers\media.py'
with open(media_path, 'r', encoding='utf-8') as f:
    media_text = f.read()

media_text = media_text.replace('subprocess.run(["killall", "aplay"], check=False)', 'subprocess.run(["killall", "paplay"], check=False)')
media_text = media_text.replace('subprocess.Popen(["aplay", "-q", target_wav])', '''
            env = dict(os.environ)
            env["XDG_RUNTIME_DIR"] = "/run/user/1000"
            env["PULSE_SERVER"] = "unix:/run/user/1000/pulse/native"
            subprocess.Popen(["paplay", "--latency-msec=20", target_wav], env=env)
''')

with open(media_path, 'w', encoding='utf-8') as f:
    f.write(media_text)
