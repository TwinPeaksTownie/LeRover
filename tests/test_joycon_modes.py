import pytest
import time
from pi4b.apps.joycon_app.joycon_driver import JoyConDriver
from pi4b.apps.joycon_app.joycon_service import JoyConService

def test_hid_parsing_modes():
    """Verify explicit parsing of Standard Full Mode (0x30) vs Simple HID Mode (0x3F)"""
    # Create driver without hardware
    driver = JoyConDriver(mock_mode=True)
    
    # 0x30 Standard Full Mode: Buttons are in byte 3, 4, 5
    # Byte 3 (Right Joycon): Y=1, X=2, B=4, A=8
    # Byte 4: R=64, ZR=128
    standard_report = bytearray(49)
    standard_report[0] = 0x30
    standard_report[3] = 0x01 # Y button
    
    driver.process_report(standard_report)
    assert driver.state.button_y == True
    
    # 0x3F Simple HID Mode: Buttons are in byte 1 and 2
    # Simple Mode Right Joycon: A=1, X=2, B=4, Y=8
    simple_report = bytearray(12)
    simple_report[0] = 0x3F
    simple_report[1] = 0x08 # Y button in simple mode
    
    driver.process_report(simple_report)
    assert driver.state.button_y == True

def test_time_based_debouncing():
    """Verify a single physical press does not register as 15 sequential clicks"""
    service = JoyConService()
    
    click_count = 0
    def on_click():
        nonlocal click_count
        click_count += 1
        
    service.subscribe("BUTTON_SR_CLICK", on_click)
    
    # Simulate 15 rapid 60Hz polls where the button is held
    for _ in range(15):
        service.state.button_sr = True
        service.process_state_transitions()
        
    # Should only register 1 click!
    assert click_count == 1
    
    # Wait for debounce window (e.g. 0.2s)
    time.sleep(0.25)
    
    # Release and press again
    service.state.button_sr = False
    service.process_state_transitions()
    
    service.state.button_sr = True
    service.process_state_transitions()
    
    assert click_count == 2
