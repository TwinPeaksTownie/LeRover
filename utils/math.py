"""Math utility functions for normalized percentage calculations, clamping, and coordinate transforms."""

def clamp(val: float, min_val: float, max_val: float) -> float:
    """Clamps a value between a minimum and maximum limit."""
    return max(min_val, min(max_val, float(val)))

def normalize_stick(raw_x: int, raw_y: int, center_x: int, center_y: int, 
                    min_x: int, max_x: int, min_y: int, max_y: int, 
                    deadzone: float = 0.0) -> tuple[float, float]:
    """Normalizes raw joystick values to a [-1.0, 1.0] range, applying a center deadzone."""
    dx = raw_x - center_x
    dy = raw_y - center_y

    span_x = (max_x - center_x) if dx >= 0 else (center_x - min_x)
    span_y = (max_y - center_y) if dy >= 0 else (center_y - min_y)
    
    span_x = max(1.0, float(span_x))
    span_y = max(1.0, float(span_y))

    norm_x = clamp(dx / span_x, -1.0, 1.0)
    norm_y = clamp(dy / span_y, -1.0, 1.0)

    if abs(norm_x) < deadzone:
        norm_x = 0.0
    if abs(norm_y) < deadzone:
        norm_y = 0.0

    return round(norm_x, 3), round(norm_y, 3)

def apply_asymmetric_slew(current: float, target: float, accel_step: float, decel_step: float) -> float:
    """Applies linear slew rate limiting, distinguishing acceleration away from zero vs braking toward zero."""
    if current == 0.0:
        if target > 0.0:
            return min(target, accel_step)
        elif target < 0.0:
            return max(target, -accel_step)
        return 0.0

    if current > 0.0:
        if target >= current:
            # Accelerating in positive direction
            return min(target, current + accel_step)
        elif target >= 0.0:
            # Decelerating toward zero
            return max(target, current - decel_step)
        else:
            # Reversing direction: brake to zero first
            return max(0.0, current - decel_step)

    # current < 0.0
    if target <= current:
        # Accelerating in negative direction
        return max(target, current - accel_step)
    elif target <= 0.0:
        # Decelerating toward zero
        return min(target, current + decel_step)
    else:
        # Reversing direction: brake to zero first
        return min(0.0, current + decel_step)

def pct_to_ticks(pct: float, min_ticks: int, max_ticks: int) -> int:
    """Converts a unipolar percentage (0.0 to 100.0) to hardware ticks."""
    clamped = clamp(pct, 0.0, 100.0)
    return int(round(min_ticks + (clamped / 100.0) * (max_ticks - min_ticks)))

def ticks_to_pct(ticks: int, min_ticks: int, max_ticks: int) -> float:
    """Converts hardware ticks to a unipolar percentage (0.0 to 100.0)."""
    span = max(1, max_ticks - min_ticks)
    return round(clamp(((ticks - min_ticks) / span) * 100.0, 0.0, 100.0), 1)
