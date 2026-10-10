import os

main_path = r'I:\refactored_rover\pi4b\daemon\main.py'
with open(main_path, 'r', encoding='utf-8') as f:
    text = f.read()

text = text.replace('from .routers import motors, apps, system', 'from .routers import motors, apps, system, media')
text = text.replace('app.include_router(system.router, prefix="/api")', 'app.include_router(system.router, prefix="/api")\napp.include_router(media.router, prefix="/api")')

with open(main_path, 'w', encoding='utf-8') as f:
    f.write(text)

