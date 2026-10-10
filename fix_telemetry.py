import os

motors_path = r'I:\refactored_rover\pi4b\daemon\routers\motors.py'
with open(motors_path, 'r', encoding='utf-8') as f:
    text = f.read()

replacement = '''
@router.get("/telemetry")
async def get_telemetry(request: Request):
    d_tel = request.app.state.drivetrain.get_telemetry()
    s_tel = request.app.state.servos.get_telemetry()
    
    hardware_telemetry = {
        "drivetrain": d_tel,
        "servos": s_tel
    }
    
    # Try to get power stats if available, otherwise mock
    try:
        from power_manager import Pi500PowerManager
        power = Pi500PowerManager().get_power_telemetry()
    except Exception:
        power = {"battery_volts": 12.0, "power_mode": "UNKNOWN"}

    return {
        "backend_online": True,
        "vosk_ready": True,
        "power": power,
        "hardware_telemetry": hardware_telemetry,
        "active_app": request.app.state.app_manager.active_app
    }
'''

import re
text = re.sub(r'@router\.get\("/telemetry"\).*?active_app\n\s*\}', replacement.strip(), text, flags=re.DOTALL)

with open(motors_path, 'w', encoding='utf-8') as f:
    f.write(text)

