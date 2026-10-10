import os

controller_path = r'I:\refactored_rover\pi4b\apps\joycon_app\controller.py'
with open(controller_path, 'r', encoding='utf-8') as f:
    code = f.read()

# Add offset variables
code = code.replace("was_active = False", "was_active = False\n        x_offset = 0.0\n        y_offset = 0.0\n        was_minus_pressed = False")

# Replace 0x3F check
code = code.replace("elif raw_report[0] == 0x3F:\n                driver.parse_report_3F(raw_report)\n                continue", "elif raw_report[0] == 0x3F:\n                report = driver.parse_report_3F(raw_report)")

# Add calibration logic
calib_logic = '''
            # --- Dynamic Calibration ---
            minus_pressed = report["buttons"].get("minus", False)
            if minus_pressed and not was_minus_pressed:
                x_offset = report["stick"]["norm_x"]
                y_offset = report["stick"]["norm_y"]
                logger.info(f"Dynamic calibration updated offsets to X: {x_offset}, Y: {y_offset}")
            was_minus_pressed = minus_pressed
            
            x_turn = report["stick"]["norm_x"] - x_offset
            '''
code = code.replace("x_turn = report[\"stick\"][\"norm_x\"]", calib_logic)

with open(controller_path, 'w', encoding='utf-8') as f:
    f.write(code)

print("controller.py patched")
