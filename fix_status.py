import os

motors_path = r'I:\refactored_rover\pi4b\daemon\routers\motors.py'
with open(motors_path, 'r', encoding='utf-8') as f:
    text = f.read()

text += '''
@router.get("/status")
async def legacy_status(request: Request):
    # Backward compatibility alias for cached UI clients
    return await get_telemetry(request)
'''

with open(motors_path, 'w', encoding='utf-8') as f:
    f.write(text)

