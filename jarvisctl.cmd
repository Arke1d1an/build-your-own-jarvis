@echo off
rem Control your assistant:  jarvisctl status ^| logs ^| update ^| restart ^| stop ^| start ^| tailscale ^| url ^| backup ^| uninstall
set "A=%*"
if "%A%"=="" set "A=status"
where py >nul 2>nul && (py -3 "%~dp0installer\jarvis_setup.py" %A% & goto :eof)
python "%~dp0installer\jarvis_setup.py" %A%
