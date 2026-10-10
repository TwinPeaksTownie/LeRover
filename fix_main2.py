import os

main_path = r'I:\refactored_rover\pi4b\daemon\main.py'
with open(main_path, 'r', encoding='utf-8') as f:
    text = f.read()

text = text.replace('subprocess.Popen(["aplay", "-q", "/home/carson/so101/assets/sounds/smw_blargg.wav"])', '''
        blarg_path = "/home/carson/touch_ui/assets/sounds/smw_blargg.wav"
        if not os.path.exists(blarg_path):
            blarg_path = "/home/carson/so101/assets/sounds/smw_blargg.wav"
        subprocess.Popen(["aplay", "-q", blarg_path])
''')

with open(main_path, 'w', encoding='utf-8') as f:
    f.write(text)

