import os

main_path = r'I:\refactored_rover\pi4b\daemon\main.py'
with open(main_path, 'r', encoding='utf-8') as f:
    text = f.read()

if 'import os' not in text:
    text = text.replace('import logging', 'import logging\nimport os')

with open(main_path, 'w', encoding='utf-8') as f:
    f.write(text)

media_path = r'I:\refactored_rover\pi4b\daemon\routers\media.py'
with open(media_path, 'r', encoding='utf-8') as f:
    text = f.read()

if 'import os' not in text:
    text = text.replace('import subprocess', 'import subprocess\nimport os')

with open(media_path, 'w', encoding='utf-8') as f:
    f.write(text)

