@echo off
rem Starts the assistant in a minimized window. Its tray icon shows what it's doing.
rem Say "Hey Jarvis", or hold Right Ctrl anywhere, to talk. To quit: right-click the tray icon > Quit.
rem Only one runs at a time: starting it again opens the chat of the running one (exit code 3 closes this window).
rem The name is remembered in Assistant\settings.json; add --name YourName once to change it.

cd /d "%~dp0"
start "Assistant" /min cmd /k "python src\assistant.py --timings --stt whisper --voice en_US-hfc_female-medium.onnx --wake hey_jarvis %* & if errorlevel 3 if not errorlevel 4 exit"
