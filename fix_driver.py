import os
path = r'I:\refactored_rover\pi4b\apps\joycon_app\joycon_driver.py'
with open(path, 'r', encoding='utf-8') as f:
    text = f.read()

replacement = '''
        # Byte 3: Right buttons
        b3 = raw[3]
        btn_y = bool(b3 & 0x01)
        btn_x = bool(b3 & 0x02)
        btn_b = bool(b3 & 0x04)
        btn_a = bool(b3 & 0x08)
        btn_r_sr = bool(b3 & 0x10)
        btn_r_sl = bool(b3 & 0x20)
        btn_r = bool(b3 & 0x40)
        btn_zr = bool(b3 & 0x80)

        # Byte 4: Shared buttons
        b4 = raw[4]
        btn_minus = bool(b4 & 0x01)
        btn_plus = bool(b4 & 0x02)

        # Byte 5: Left buttons
        b5 = raw[5]
        btn_down = bool(b5 & 0x01)
        btn_up = bool(b5 & 0x02)
        btn_right = bool(b5 & 0x04)
        btn_left = bool(b5 & 0x08)
        btn_l_sr = bool(b5 & 0x10)
        btn_l_sl = bool(b5 & 0x20)
        btn_l = bool(b5 & 0x40)
        btn_zl = bool(b5 & 0x80)
'''

text = text.replace('''
        # Byte 3: Right buttons
        b3 = raw[3]
        btn_y = bool(b3 & 0x01)
        btn_x = bool(b3 & 0x02)
        btn_b = bool(b3 & 0x04)
        btn_a = bool(b3 & 0x08)
        btn_r = bool(b3 & 0x40)
        btn_zr = bool(b3 & 0x80)

        # Byte 4: Shared buttons
        b4 = raw[4]
        btn_minus = bool(b4 & 0x01)
        btn_plus = bool(b4 & 0x02)

        # Byte 5: Left buttons
        b5 = raw[5]
        btn_down = bool(b5 & 0x01)
        btn_up = bool(b5 & 0x02)
        btn_right = bool(b5 & 0x04)
        btn_left = bool(b5 & 0x08)
        btn_l = bool(b5 & 0x40)
        btn_zl = bool(b5 & 0x80)
'''.strip(), replacement.strip())

dict_old = '''
            "buttons": {
                "a": btn_a, "b": btn_b, "x": btn_x, "y": btn_y,
                "r": btn_r, "zr": btn_zr,
                "plus": btn_plus, "minus": btn_minus,
                "up": btn_up, "down": btn_down,
                "left": btn_left, "right": btn_right,
                "l": btn_l, "zl": btn_zl,
            },
'''

dict_new = '''
            "buttons": {
                "a": btn_a, "b": btn_b, "x": btn_x, "y": btn_y,
                "r": btn_r, "zr": btn_zr,
                "plus": btn_plus, "minus": btn_minus,
                "up": btn_up, "down": btn_down,
                "left": btn_left, "right": btn_right,
                "l": btn_l, "zl": btn_zl,
                "sr": btn_l_sr if self.is_left else btn_r_sr,
                "sl": btn_l_sl if self.is_left else btn_r_sl,
                "r_sr": btn_r_sr, "r_sl": btn_r_sl,
            },
'''
text = text.replace(dict_old.strip(), dict_new.strip())

with open(path, 'w', encoding='utf-8') as f:
    f.write(text)
