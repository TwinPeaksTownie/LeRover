# Rover Workspace Architecture & Code Contracts

### 1. JSON Single Source of Truth & Fail-Fast Contracts
- **Configuration in JSON Only**: All hardware limits, speeds, accelerations, timeouts, and network hosts must live in `config/*.json`. Never hardcode fallback values or default constants in Python or JS.
- **Direct Bracket Indexing**: Read configuration and telemetry dictionaries using direct bracket access (`config["key"]`) so missing keys raise an immediate `KeyError`. Never use `.get()` with fallback defaults.
- **Loud Failure Modes**: Never swallow exceptions with `except: pass`. Raise descriptive errors when hardware reads or network calls fail.

### 2. Deployment, SSH, and Hardware Rules
- **Use Python Tools, Never Shell One-Liners**: Always use the Python modules in `tools/` (`tools/deploy_to_pi.py` and `tools/pi_utils/`) or clean Python scripts for SSH, deployment, service restarts, and telemetry checks. Never run nested-quote `ssh ... "python3 -c ..."` one-liners.
- **Single Process on `/dev/ttyACM0`**: `backend.service` exclusively owns the servo serial bus (`/dev/ttyACM0`). Never run standalone serial scripts against `/dev/ttyACM0` while `backend.service` is running.
- **Default Post-Deploy Restart**: After deploying daemon or UI changes to the Pi (`192.168.0.86`), restart `backend.service` and `touchscreen.service` (or run `tools/reboot_pi.py` when a full reboot is requested) before running the live verification test.
