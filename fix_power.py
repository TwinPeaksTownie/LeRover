import os

motors_path = r'I:\refactored_rover\pi4b\daemon\routers\motors.py'
with open(motors_path, 'r', encoding='utf-8') as f:
    text = f.read()

text = text.replace('from power_manager import Pi500PowerManager', 'from daemon.power_manager import Pi500PowerManager')

with open(motors_path, 'w', encoding='utf-8') as f:
    f.write(text)
