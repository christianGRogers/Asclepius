@echo off
rem trillium-login-status.cmd (D65, #439): runs `trillium-login --status` inside WSL. README.md, "An agent starts
rem the login". It takes no arguments and never expands any, so nothing a caller adds can run.
setlocal EnableExtensions EnableDelayedExpansion
if defined WSLENV (set "WSLENV=!WSLENV!:TRILLIUM_RUN_CALLER/u") else (set "WSLENV=TRILLIUM_RUN_CALLER/u")
rem The WSL distribution: env TRILLIUM_WSL_DISTRO, default Ubuntu, passed as "wsl.exe -d" so a Docker Desktop
rem that makes its own distribution the default cannot send this elsewhere (#439). Read only with delayed
rem expansion, and refused unless it is letters, digits, . _ - (every allowed character deleted, nothing left).
set "TR_DISTRO=!TRILLIUM_WSL_DISTRO!"
if not defined TR_DISTRO set "TR_DISTRO=Ubuntu"
set "TR_REST=!TR_DISTRO:~0,64!"
if not "!TR_REST!"=="!TR_DISTRO!" goto :bad_distro
for %%c in (a b c d e f g h i j k l m n o p q r s t u v w x y z 0 1 2 3 4 5 6 7 8 9 . _ -) do if defined TR_REST set "TR_REST=!TR_REST:%%c=!"
if defined TR_REST goto :bad_distro
wsl.exe -d "!TR_DISTRO!" -e trillium-login --status
exit /b %ERRORLEVEL%
goto :eof
:bad_distro
echo trillium: TRILLIUM_WSL_DISTRO must be a WSL distribution name (letters, digits, . _ -) 1>&2
exit /b 2
