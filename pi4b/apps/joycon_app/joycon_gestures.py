import time
from enum import Enum, auto

class JoyConEvent(Enum):
    BUTTON_Y_CLICK = auto()
    BUTTON_B_SINGLE_CLICK = auto()
    BUTTON_B_HOLD_2S = auto()
    BUTTON_A_HELD_2S = auto()
    BUTTON_SR_CLICK = auto()
    BUTTON_SL_CLICK = auto()
    MINUS_CLICK = auto()
    STICK_UPDATE = auto()
    THROTTLE_UPDATE = auto()

class GestureEngine:
    def __init__(self):
        self.last_state = {}
        self.press_times = {}
        self.emitted_holds = set()

    def process_report(self, report: dict, callbacks: dict):
        now = time.time()
        buttons = report.get("buttons", {})
        
        # Stick Update
        if "STICK_UPDATE" in callbacks:
            callbacks["STICK_UPDATE"](report["stick"])

        # Throttle (R/ZR) Update
        if "THROTTLE_UPDATE" in callbacks:
            btn_r = buttons.get("r", False)
            btn_zr = buttons.get("zr", False)
            throttle = 0.0
            if btn_r and not btn_zr: throttle = 1.0
            elif btn_zr and not btn_r: throttle = -1.0
            callbacks["THROTTLE_UPDATE"](throttle)

        # Button processing
        for btn, is_pressed in buttons.items():
            was_pressed = self.last_state.get(btn, False)
            
            if is_pressed and not was_pressed:
                # Just pressed
                self.press_times[btn] = now
            elif not is_pressed and was_pressed:
                # Just released
                # press_duration = now - self.press_times.get(btn, now)
                
                # Clicks
                if btn not in self.emitted_holds:
                    if btn == "y":
                        if "BUTTON_Y_CLICK" in callbacks: callbacks["BUTTON_Y_CLICK"]()
                    elif btn == "b":
                        if "BUTTON_B_SINGLE_CLICK" in callbacks: callbacks["BUTTON_B_SINGLE_CLICK"]()
                    elif btn in ["sr", "r_sr", "l_sr"]:
                        if "BUTTON_SR_CLICK" in callbacks: callbacks["BUTTON_SR_CLICK"]()
                    elif btn in ["sl", "r_sl", "l_sl"]:
                        if "BUTTON_SL_CLICK" in callbacks: callbacks["BUTTON_SL_CLICK"]()
                    elif btn == "minus":
                        if "MINUS_CLICK" in callbacks: callbacks["MINUS_CLICK"]()
                else:
                    self.emitted_holds.remove(btn)
                    
            elif is_pressed and was_pressed:
                # Held down
                press_duration = now - self.press_times.get(btn, now)
                if btn == "b" and press_duration >= 2.0 and btn not in self.emitted_holds:
                    if "BUTTON_B_HOLD_2S" in callbacks: callbacks["BUTTON_B_HOLD_2S"]()
                    self.emitted_holds.add("b")
                elif btn == "a" and press_duration >= 1.0 and btn not in self.emitted_holds:
                    if "BUTTON_A_HELD_2S" in callbacks: callbacks["BUTTON_A_HELD_2S"]()
                    self.emitted_holds.add("a")

            self.last_state[btn] = is_pressed
