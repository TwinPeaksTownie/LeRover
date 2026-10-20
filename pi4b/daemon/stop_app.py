import logging
import signal
import subprocess
from typing import Optional

logger = logging.getLogger("daemon.stop_app")


def stop_app(
    app_manager,
    send_sigint: bool = True,
    move_to_transition: bool = True,
    transition_pose: Optional[str] = None,
) -> None:
    """Cleanly stops the active application process, zeroes the drivetrain, and optionally moves to transition pose."""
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

        if move_to_transition and (app_name is not None or proc is not None or bb_was_active):
            pose_key = transition_pose if transition_pose is not None else backend.transition_pose_name
            try:
                app_manager.move_to_transition_pose(pose_key)
            except Exception as e:
                logger.error("Failed moving to transition pose '%s' on app stop: %s", pose_key, e)
