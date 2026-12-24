@echo off
rem trillium-login-status.cmd (D65, #439): runs `trillium-login --status` inside WSL. README.md, "An agent starts
rem the login". It takes no arguments and never expands any, so nothing a caller adds can run.
setlocal EnableExtensions EnableDelayedExpansion
if defined WSLENV (set "WSLENV=!WSLENV!:TRILLIUM_RUN_CALLER/u") else (set "WSLENV=TRILLIUM_RUN_CALLER/u")
wsl.exe -e trillium-login --status
exit /b %ERRORLEVEL%
