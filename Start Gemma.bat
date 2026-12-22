@echo off
rem Starts Gemma in a minimized window. Her tray icon shows what she's doing.
rem Hold Right Ctrl anywhere to talk. To quit: right-click the tray icon > Quit Gemma.

cd /d "%~dp0"
start "Gemma" /min cmd /k python gemma_assistant.py --timings --stt whisper --voice en_US-lessac-medium.onnx %*
