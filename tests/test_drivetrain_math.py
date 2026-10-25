import pytest
import time
from utils.math import apply_asymmetric_slew

def test_slew_acceleration():
    # Accelerating from zero
    result = apply_asymmetric_slew(current=0.0, target=1.0, accel_step=0.1, decel_step=0.2)
    assert result == 0.1

    # Continuing to accelerate
    result = apply_asymmetric_slew(current=0.1, target=1.0, accel_step=0.1, decel_step=0.2)
    assert result == 0.2
    
def test_slew_deceleration():
    # Decelerating toward zero
    result = apply_asymmetric_slew(current=0.5, target=0.0, accel_step=0.1, decel_step=0.2)
    assert result == 0.3

def test_slew_reversing():
    # Hard reverse should brake to 0 first based on decel_step
    result = apply_asymmetric_slew(current=0.5, target=-1.0, accel_step=0.1, decel_step=0.2)
    assert result == 0.3

    result = apply_asymmetric_slew(current=0.1, target=-1.0, accel_step=0.1, decel_step=0.2)
    assert result == 0.0

def test_slew_overshoot():
    # Should not overshoot target
    result = apply_asymmetric_slew(current=0.95, target=1.0, accel_step=0.1, decel_step=0.2)
    assert result == 1.0

def test_slew_negative_direction():
    # Accelerating in negative direction
    result = apply_asymmetric_slew(current=-0.1, target=-1.0, accel_step=0.1, decel_step=0.2)
    assert result == -0.2

    # Decelerating toward zero from negative
    result = apply_asymmetric_slew(current=-0.5, target=0.0, accel_step=0.1, decel_step=0.2)
    assert result == -0.3
