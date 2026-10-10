import sys
sys.path.insert(0, '/home/carson/touch_ui')
from daemon.routers.media import get_audio_file
print('RESULT:', get_audio_file('smw_blargg'))
