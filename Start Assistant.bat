@echo off
rem Starts the assistant in a minimized window. Its tray icon shows what it's doing.
rem Say "Hey Jarvis", or hold Right Ctrl anywhere, to talk. To quit: right-click the tray icon > Quit.
rem The name is remembered in Assistant\settings.json; add --name YourName once to change it.

cd /d "%~dp0"
start "Assistant" /min cmd /k python assistant.py --timings --stt whisper --voice en_US-lessac-medium.onnx --wake hey_jarvis --model lfm3-omni %*
