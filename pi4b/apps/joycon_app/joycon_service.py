import time
import logging
from typing import Callable, Dict

from joycon_driver import JoyConDriver
from joycon_gestures import GestureEngine, JoyConEvent

logger = logging.getLogger("joycon.service")

class JoyConService:
    """The Daemon & PubSub Layer for hardware polling."""
    def __init__(self):
        self.driver = JoyConDriver()
        self.gesture_engine = GestureEngine()
        self.callbacks: Dict[str, Callable] = {}
        self.running = False

    def subscribe(self, event_name: str, callback: Callable):
        self.callbacks[event_name] = callback

    def start_polling(self):
        self.running = True
        logger.info("Searching for Joy-Con...")
        while self.running and not self.driver.open():
            time.sleep(1.0)
            
        if not self.running:
            return
            
        logger.info(f"Connected to {self.driver.controller_type}. Starting 60Hz loop...")
        
        while self.running:
            raw_report = self.driver.read_report(timeout_ms=50)
            if not raw_report:
                continue
                
            report = None
            if raw_report[0] == 0x30:
                report = self.driver.parse_report_30(raw_report)
            elif raw_report[0] == 0x3F:
                report = self.driver.parse_report_3F(raw_report)
                
            if report:
                self.gesture_engine.process_report(report, self.callbacks)
            
            time.sleep(1/60.0)

    def stop(self):
        self.running = False
        self.driver.close()
