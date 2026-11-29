FansCut for Windows (portable)
==============================

1. Unzip this folder anywhere you can write to (not Program Files).
2. Double-click FansCut.bat. Your browser opens http://127.0.0.1:6464.
3. Close the window to stop it.

Your settings and data are in the "config" folder here. To update, unzip the new version over a new
folder and copy "config" across.

Other commands, from a Command Prompt in this folder:
  FansCut.bat serve             run the web app (the default if you just double-click)
  FansCut.bat scan              list series from the configured sources
  FansCut.bat doctor            check ffmpeg and directories

The "python" folder is an embedded Python with FansCut installed; "ffmpeg" holds ffmpeg and ffprobe
(a GPL build from https://github.com/BtbN/FFmpeg-Builds, its license is in ffmpeg\LICENSE.txt).

https://github.com/jhd3197/FansCut
