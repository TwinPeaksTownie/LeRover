import json
import re

api_js_path = r'I:\refactored_rover\pi4b\touchscreen\static\js\api.js'
with open(api_js_path, 'r', encoding='utf-8') as f:
    api_js = f.read()

# Fix fetchStatus
api_js = api_js.replace("safeFetch('/api/status?t=' + timestamp, {}, 1000);", "safeFetch('/api/motor/telemetry?t=' + timestamp, {}, 1000);")

# Fix sendSliderMove
api_js = api_js.replace("safeFetch('/api/slider', {", "safeFetch('/api/motor/servo', {")
api_js = api_js.replace("body: JSON.stringify({ id: 8, target: parseInt(targetVal, 10), value: parseInt(targetVal, 10) })", "body: JSON.stringify({ app_name: 'ui', servo_id: 8, target: parseInt(targetVal, 10) / 100.0 })")

with open(api_js_path, 'w', encoding='utf-8') as f:
    f.write(api_js)

print("api.js patched")
