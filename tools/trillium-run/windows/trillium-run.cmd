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
wsl.exe -e trillium-run !TR_ARGS!
exit /b !ERRORLEVEL!
