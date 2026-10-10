import os

main_path = r'I:\refactored_rover\pi4b\daemon\main.py'
with open(main_path, 'r', encoding='utf-8') as f:
    text = f.read()

if 'import logging' not in text:
    text = 'import logging\n' + text

with open(main_path, 'w', encoding='utf-8') as f:
    f.write(text)

