import json
from pi_utils.ssh import execute_remote_command

cmd = """python3 -c '
import json
with open("/home/carson/refactored_rover/pi4b/apps/beat_bandit/library/manifest.json") as f:
    m = json.load(f)
print("Track count:", len(m))
for tid, meta in m.items():
    title = meta["title"]
    print("=== Track:", tid, title, "===")
    choreo = meta["choreography"]
    tracks = choreo["tracks"]
    s8 = tracks["s8_gantry"]
    print("  s8_gantry blocks:", len(s8))
    for b in s8:
        print("    block:", b["id"], b["mode"], "target_pos_rom:", b["target_pos_rom"], "speed:", b["speed"], "start:", b["start_sec"], "end:", b["end_sec"])
'"""
res = execute_remote_command(cmd)
print(res["stdout"])
if res["stderr"]:
    print("STDERR:", res["stderr"])
