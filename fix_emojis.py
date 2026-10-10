import os

apps_path = r'I:\refactored_rover\pi4b\daemon\routers\apps.py'
with open(apps_path, 'r', encoding='utf-8') as f:
    text = f.read()

import re
text = re.sub(r'"icon": "\?\?"', '"icon": "🎮"', text, count=1)
text = re.sub(r'"icon": "\?\?\?"', '"icon": "🕹️"', text, count=1)
text = re.sub(r'"icon": "\?\?"', '"icon": "🎵"', text, count=1)
text = re.sub(r'"icon": "\?\?\?"', '"icon": "🎙️"', text, count=1)

with open(apps_path, 'w', encoding='utf-8') as f:
    f.write(text)
