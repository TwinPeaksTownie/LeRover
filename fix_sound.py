import os

main_path = r'I:\refactored_rover\pi4b\daemon\main.py'
with open(main_path, 'r', encoding='utf-8') as f:
    text = f.read()

replacement = '''
    try:
        blarg_path = "/home/carson/aux_servo_interface/assets/sounds/smw_blargg.wav"
        logging.info(f"Playing startup sound: {blarg_path}")
        subprocess.Popen(["aplay", "-q", blarg_path])
    except Exception as e:
        logging.error(f"Failed to play startup sound: {e}")
'''
import re
text = re.sub(r'try:\s+blarg_path =.*?except Exception:\s+pass', replacement.strip(), text, flags=re.DOTALL)

with open(main_path, 'w', encoding='utf-8') as f:
    f.write(text)

