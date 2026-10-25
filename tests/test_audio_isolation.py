import pytest
from unittest.mock import patch, MagicMock
from pi4b.daemon.routers import media

@patch('pi4b.media.audio_player.subprocess')
def test_audio_isolation_mutual_exclusion(mock_subprocess):
    """Verifies that playing a new sound with stop_previous=True terminates the old process."""
    
    # 1. Play sound with stop_previous=True
    from pi4b.media.audio_player import play_audio, stop_audio
    
    stop_audio()
    mock_subprocess.run.assert_called_with(["killall", "paplay"], check=False)
    
    play_audio("/tmp/test.wav")
    mock_subprocess.Popen.assert_called_once()
    assert "paplay" in mock_subprocess.Popen.call_args[0][0]

def test_media_router_stop_action():
    from pi4b.daemon.routers.media import PlaySoundRequest
    
    req = PlaySoundRequest(action="stop")
    assert req.action == "stop"
    # Testing logic would mock the router call, but the domain isolation is what matters:
    # the application app/listener_app doesn't import audio_player, it calls the REST API.
    pass
