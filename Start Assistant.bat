@echo off
rem Starts the assistant without a window. Its tray icon shows what it's doing.
rem Say "Hey Jarvis", or hold Right Ctrl anywhere, to talk. To quit: right-click the tray icon > Quit.
rem What it reports is in the logs folder, one file for each day. To see it in a window instead, run src\assistant.py with python.
rem Only one runs at a time: starting it again opens the chat of the running one.
rem The name is remembered in Assistant\settings.json; add --name YourName once to change it.

cd /d "%~dp0"
start "" pythonw src\start.py --timings --stt whisper --voice en_US-hfc_female-medium.onnx --wake hey_jarvis %*
