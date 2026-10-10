import os

html_path = r'I:\refactored_rover\pi4b\touchscreen\static\index.html'
with open(html_path, 'r', encoding='utf-8') as f:
    text = f.read()

text = text.replace('app.js?v=3.0', 'app.js?v=4.0')
with open(html_path, 'w', encoding='utf-8') as f:
    f.write(text)

main_path = r'I:\refactored_rover\pi4b\daemon\main.py'
with open(main_path, 'r', encoding='utf-8') as f:
    text = f.read()

text = text.replace('blarg_path = "/home/carson/touch_ui/assets/sounds/smw_blargg.wav"', 'blarg_path = "/home/carson/aux_servo_interface/assets/sounds/smw_blargg.wav"')

with open(main_path, 'w', encoding='utf-8') as f:
    f.write(text)

