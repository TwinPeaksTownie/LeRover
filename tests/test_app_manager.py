import pytest
import time
from daemon.app_manager import AppManager

def test_app_manager_basic_lock():
    manager = AppManager()
    
    assert manager.request_control("app1") == True
    assert manager.has_control("app1") == True
    assert manager.has_control("app2") == False
    
    # Another app cannot grab control if priority is default
    assert manager.request_control("app2") == False

def test_app_manager_priority_override():
    manager = AppManager()
    
    manager.request_control("app1", priority=0)
    assert manager.has_control("app1") == True
    
    # app2 requests with priority >= 10
    assert manager.request_control("app2", priority=10) == True
    
    assert manager.has_control("app2") == True
    assert manager.has_control("app1") == False

def test_app_manager_timeout():
    manager = AppManager()
    manager.timeout_sec = 0.1 # short timeout for testing
    
    manager.request_control("app1")
    assert manager.has_control("app1") == True
    
    time.sleep(0.15)
    
    # Should be expired
    assert manager.has_control("app1") == False
    
    # Now app2 should be able to get it
    assert manager.request_control("app2") == True

def test_app_manager_release():
    manager = AppManager()
    
    manager.request_control("app1")
    assert manager.has_control("app1") == True
    
    manager.release_control("app1")
    assert manager.has_control("app1") == False
    
    # app2 can grab it
    assert manager.request_control("app2") == True
