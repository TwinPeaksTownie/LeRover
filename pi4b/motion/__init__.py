"""Backward compatibility wrapper for pi4b.apps.beat_bandit.motion."""
from pi4b.apps.beat_bandit.motion import compiler, player
from pi4b.apps.beat_bandit.motion.compiler import (
    compile_choreography_tracks,
    load_choreography_probabilities,
    get_choreography_probabilities_path,
    load_choreo_settings,
    get_choreo_settings_path,
    load_dance_presets,
    get_dance_presets_path,
    validate_probabilities_schema,
    ROM_POSES,
)
from pi4b.apps.beat_bandit.motion.player import ChoreographyPlayer

__all__ = [
    "compiler",
    "player",
    "compile_choreography_tracks",
    "load_choreography_probabilities",
    "get_choreography_probabilities_path",
    "load_choreo_settings",
    "get_choreo_settings_path",
    "load_dance_presets",
    "get_dance_presets_path",
    "validate_probabilities_schema",
    "ROM_POSES",
    "ChoreographyPlayer",
]
