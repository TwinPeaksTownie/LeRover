import os

media_path = r'I:\refactored_rover\pi4b\daemon\routers\media.py'
with open(media_path, 'r', encoding='utf-8') as f:
    text = f.read()

text = text.replace('return f"/home/carson/so101/assets/sounds/{file_name}"', '''
                search_dirs = [
                    "/home/carson/so101/assets/sounds",
                    "/home/carson/touch_ui/assets/sounds",
                    "/home/carson/mario_sounds"
                ]
                for d in search_dirs:
                    cand = os.path.join(d, file_name)
                    if os.path.exists(cand):
                        return cand
                # Fallback to touch_ui if we can't find it locally (maybe not mounted)
                return f"/home/carson/touch_ui/assets/sounds/{file_name}"
''')

with open(media_path, 'w', encoding='utf-8') as f:
    f.write(text)

