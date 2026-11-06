import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pi_utils.ssh import get_ssh_client

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROVER_CONFIG_PATH = os.path.join(REPO_ROOT, "config", "rover_config.json")


def run_remote_strict(client, cmd: str) -> str:
    stdin, stdout, stderr = client.exec_command(cmd)
    out = stdout.read().decode("utf-8", errors="replace").strip()
    err = stderr.read().decode("utf-8", errors="replace").strip()
    exit_code = stdout.channel.recv_exit_status()
    if exit_code != 0:
        raise RuntimeError(f"Remote command failed (exit {exit_code}): {cmd}\nSTDERR: {err}\nSTDOUT: {out}")
    return out


def main():
    if not os.path.exists(ROVER_CONFIG_PATH):
        raise FileNotFoundError(f"Missing configuration file: {ROVER_CONFIG_PATH}")

    with open(ROVER_CONFIG_PATH, "r", encoding="utf-8") as f:
        config = json.load(f)

    touch_cfg = config["touchscreen"]
    device_name = touch_cfg["device_name"]
    output_name = touch_cfg["output_name"]
    mouse_emulation = touch_cfg["mouse_emulation"]
    udev_rule_path = touch_cfg["udev_rule_path"]
    labwc_rc_path = touch_cfg["labwc_rc_path"]
    calib_matrix = touch_cfg["libinput_calibration_matrix"]

    rule_content = (
        f'SUBSYSTEM=="input", KERNEL=="event*", ATTRS{{name}}=="{device_name}", '
        f'ENV{{LIBINPUT_CALIBRATION_MATRIX}}="{calib_matrix}"\n'
    )

    rc_xml_content = (
        '<?xml version="1.0"?>\n'
        '<openbox_config xmlns="http://openbox.org/3.4/rc">\n'
        f'  <touch deviceName="{device_name}" mapToOutput="{output_name}" mouseEmulation="{mouse_emulation}"/>\n'
        '  <libinput>\n'
        f'    <device category="{device_name}">\n'
        f'      <calibrationMatrix>{calib_matrix}</calibrationMatrix>\n'
        '    </device>\n'
        '  </libinput>\n'
        '</openbox_config>\n'
    )

    print(f"Connecting to Pi to apply touchscreen calibration ({calib_matrix})...")
    client = get_ssh_client()
    try:
        sftp = client.open_sftp()
        try:
            with sftp.file("/tmp/99-ads7846-touch.rules", "w") as rf:
                rf.write(rule_content)
            with sftp.file(labwc_rc_path, "w") as lrf:
                lrf.write(rc_xml_content)
        finally:
            sftp.close()

        run_remote_strict(client, f"sudo mv /tmp/99-ads7846-touch.rules {udev_rule_path}")
        run_remote_strict(client, f"sudo chown root:root {udev_rule_path} && sudo chmod 644 {udev_rule_path}")
        run_remote_strict(client, "sudo udevadm control --reload-rules")
        run_remote_strict(client, "sudo udevadm trigger --subsystem-match=input --action=change")
        run_remote_strict(client, "sudo systemctl restart lightdm")

        verify_out = run_remote_strict(client, "sudo libinput list-devices")
        print(verify_out)
    finally:
        client.close()


if __name__ == "__main__":
    main()
