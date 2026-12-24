@echo off
rem trillium-run.cmd (D65, #439): forwards to trillium-run inside WSL. README.md, "Windows (WSL)".
rem
rem cmd re-parses the arguments as a command line wherever they are expanded, so a plain forward would run
rem whatever follows an & or | in an argument. This file expands them only once, inside REM, whose text
rem cmd never parses; ECHO ON writes that line to a file, and it is read back into a variable that is
rem only ever used with delayed expansion (!TR_ARGS!), which cmd does not parse again either. wsl.exe
rem then splits it into argv itself, and "wsl.exe -e" runs trillium-run with no shell. So & | %% ^ < >
rem quotes and spaces reach trillium-run as literal text, and its allowlist refuses them.
rem (The capture is jeb's, dostips.com: "How to receive even the strangest command line parameters".)
setlocal EnableExtensions DisableDelayedExpansion
set "TR_TMP=%TEMP%\trillium-run-args-%RANDOM%-%RANDOM%-%RANDOM%.txt"
setlocal
set "prompt="
for %%a in (1) do (
    echo on
    for %%b in (1) do rem * #%*#
    @echo off
) > "%TR_TMP%"
endlocal
set "TR_ARGS="
for /F "usebackq delims=" %%L in ("%TR_TMP%") do set "TR_ARGS=%%L"
del "%TR_TMP%" >nul 2>&1
setlocal EnableDelayedExpansion
set "TR_ARGS=!TR_ARGS:*#=!"
set "TR_ARGS=!TR_ARGS:~0,-2!"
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
wsl.exe -d "!TR_DISTRO!" -e trillium-run !TR_ARGS!
exit /b !ERRORLEVEL!
goto :eof
:bad_distro
echo trillium: TRILLIUM_WSL_DISTRO must be a WSL distribution name (letters, digits, . _ -) 1>&2
exit /b 2
