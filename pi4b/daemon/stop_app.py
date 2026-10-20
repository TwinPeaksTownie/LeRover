import logging
import signal
import subprocess
from typing import Optional

logger = logging.getLogger("daemon.stop_app")


def return_to_stand(backend, duration: Optional[float] = None) -> bool:
    """Commands Servos 1-8 to the canonical stand posture from follower.json and holds Register 40 torque."""
    if backend is None:
        return False

    stand_pose = backend.stand_pose
    move_dur = float(duration) if duration is not None else float(backend.stand_duration_sec)
    return bool(backend.set_multi_servo_targets(stand_pose, duration=move_dur))


def stop_app(app_manager, send_sigint: bool = True, move_to_stand: bool = True) -> None:
    """Cleanly stops the active application process, zeroes the drivetrain, and optionally returns to stand."""
    if app_manager is None:
        return

    with app_manager._lock:
        proc = app_manager.active_proc
        app_name = app_manager.active_app
        app_manager.active_app = None
        app_manager.active_proc = None

    bb_was_active = False
    if hasattr(app_manager, "beat_bandit_app") and app_manager.beat_bandit_app is not None:
        bb_app = app_manager.beat_bandit_app
        try:
            if (bb_app.player is not None and bb_app.player.is_playing) or bb_app.current_state in ("DANCING", "PREVIEWING", "DOWNLOADING"):
                bb_was_active = True
            if bb_was_active or app_name in ("beat_bandit", "beat_bandit_app"):
                logger.info("Stopping Beat Bandit dance session during app teardown...")
                bb_app.stop_dance(release_control=True)
        except Exception as e:
            logger.warning("Failed stopping beat_bandit_app during teardown: %s", e)

    if proc is not None:
        logger.info("🛑 Cleanly stopping active app '%s' (PID %d)...", app_name, proc.pid)
        try:
            if send_sigint:
                proc.send_signal(signal.SIGINT)
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    try:
                        proc.wait(timeout=1.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
            else:
                proc.terminate()
                try:
                    proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
        except Exception as e:
            logger.error("Error terminating app process: %s", e)

    backend = app_manager.backend
    if backend is not None:
        try:
            backend.set_drive(0.0, 0.0)
        except Exception as e:
            logger.debug("Failed damping drive on app stop: %s", e)

        if move_to_stand and (app_name is not None or proc is not None or bb_was_active):
            try:
                return_to_stand(backend)
            except Exception as e:
                logger.error("Failed returning to stand pose on app stop: %s", e)
