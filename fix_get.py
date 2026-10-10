import os
path = r'I:\refactored_rover\pi4b\apps\joycon_app\controller.py'
with open(path, 'r', encoding='utf-8') as f:
    text = f.read()

text = text.replace('report["buttons"].get("r_sr", False)', 'report["buttons"]["r_sr"]')
text = text.replace('report["buttons"].get("sr", False)', 'report["buttons"]["sr"]')
text = text.replace('report["buttons"].get("r_sl", False)', 'report["buttons"]["r_sl"]')
text = text.replace('report["buttons"].get("sl", False)', 'report["buttons"]["sl"]')
text = text.replace('report["buttons"].get("r", False)', 'report["buttons"]["r"]')
text = text.replace('report["buttons"].get("zr", False)', 'report["buttons"]["zr"]')
text = text.replace('report["buttons"].get("minus", False)', 'report["buttons"]["minus"]')

with open(path, 'w', encoding='utf-8') as f:
    f.write(text)
