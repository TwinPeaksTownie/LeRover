import time
import threading
from typing import Optional

class AppManager:
    """Traffic cop that manages which app has priority to drive the hardware."""
    def __init__(self):
        self._lock = threading.Lock()
        self.active_app: Optional[str] = None
        self.last_ping: float = 0.0
        self.timeout_sec = 2.0

    def request_control(self, app_name: str, priority: int = 0) -> bool:
        """Returns True if the app is granted control. Refreshes lease if already active."""
        now = time.time()
        with self._lock:
            if self.active_app is None or (now - self.last_ping) > self.timeout_sec:
                self.active_app = app_name
                self.last_ping = now
                return True
            
            if self.active_app == app_name:
                self.last_ping = now
                return True
            
            # High priority apps (like joycon_app) could override here if needed
            if priority >= 10:
                self.active_app = app_name
                self.last_ping = now
                return True
                
            return False

    def release_control(self, app_name: str) -> None:
        """Explicitly releases control for an app."""
        with self._lock:
            if self.active_app == app_name:
                self.active_app = None

    def has_control(self, app_name: str) -> bool:
        """Checks if an app currently holds the lock."""
        now = time.time()
        with self._lock:
            if self.active_app == app_name and (now - self.last_ping) <= self.timeout_sec:
                return True
            if self.active_app == app_name and (now - self.last_ping) > self.timeout_sec:
                self.active_app = None # Lazy expiration
            return False
