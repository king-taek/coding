@echo off
REM AOI Recipe Verification - run (GUI only, no console window; uses pythonw).
REM Sits in the install folder next to python\ and app\; double-click it (or the
REM "AOI" shortcut the app creates next to it, which carries the app icon).
REM
REM AOI-LAUNCHER 2
REM   ^ marker line: the app reads this exact text to know this bat can restart the
REM     app by itself after an update (wait for the old process, swap, roll back).
REM     Do not edit or remove it. Raise the number when the contract changes.
REM
REM This bat IS the launcher (there is no exe launcher any more; company security
REM deletes unsigned exe files):
REM   0) if the app restarted us (AOI_RESTART_PID), wait until that process is gone
REM   1) roll back: the new version swapped in last time never reached its window
REM      (app\.boot_pending is still there) -> put app.old back, remember the bad one
REM   2) apply a staged update: app.new -> app (keeps the old app on any failure)
REM   3) tell the app a launcher exists (AOI_APP_HOME), so the next update is
REM      staged into app.new instead of being written over the running app\
REM Every failure path below ends in "run the app that is there as is".
REM The old app (app.old) is kept until the new one shows its window; the app removes
REM it then (updater.confirm_boot). Steps are logged in swap.log next to this file.
REM   run_aoi.bat debug  -> same, but in this console with errors visible
REM                         (that is what run_aoi_debug.bat does).
REM Waiting uses ping (timeout can return at once in a window-less cmd).
cd /d "%~dp0"
set "ROOT=%~dp0"
set "ROOT=%ROOT:~0,-1%"
set "SWAPLOG=%ROOT%\swap.log"

REM -- 0) wait for the app that restarted us --------------------------------
if defined AOI_RESTART_PID call :wait_pid
set "AOI_RESTART_PID="

REM -- 1) roll back a new version that never reached its window ---------------
set "BOOTING="
if exist "app\.boot_pending" call :booting
if not defined BOOTING if exist "app\.boot_pending" if exist "app.old\" call :rollback

REM -- 2) swap ---------------------------------------------------------------
REM A previous swap was cut off between the two renames: recover first.
if not exist "app\" (
    if exist "app.new\" (
        ren "app.new" "app"
    ) else if exist "app.old\" (
        ren "app.old" "app"
    )
) else if exist "app.new\" if not defined BOOTING (
    call :swap
)

REM -- 3) launch -------------------------------------------------------------
REM Use ONLY the bundled packages. Without this, a same-version Python on the PC
REM lets its user site-packages win over python\, so the app runs on that PC's
REM packages instead of the bundled ones.
set "PYTHONNOUSERSITE=1"
set "AOI_APP_HOME=%ROOT%"
if not exist "%ROOT%\python\pythonw.exe" (
    echo [ERROR] python\pythonw.exe not found.
    echo         Unzip the delivered archive again, or run the portable build.
    pause
    exit /b 1
)
if /i "%~1"=="debug" (
    "%ROOT%\python\python.exe" "%ROOT%\app\main.py"
    echo.
    echo [EXITED] If there is an error ^(traceback^) above, please report it.
    pause
    exit /b 0
)
REM Lite build, first run: no .deps_installed yet -> the app installs libraries
REM with pip. Show a console (python.exe) so the user sees it is working.
if not exist "%ROOT%\.deps_installed" if exist "%ROOT%\python\python.exe" (
    start "" "%ROOT%\python\python.exe" "%ROOT%\app\main.py"
    exit /b 0
)
start "" "%ROOT%\python\pythonw.exe" "%ROOT%\app\main.py"
exit /b 0

REM ===========================================================================
REM Subroutines (only reached with "call"; the lines above always exit first).
REM ===========================================================================

:log
>>"%SWAPLOG%" echo %date% %time% %~1
goto :eof

:wait_pid
REM Up to ~15 s for the old app (AOI_RESTART_PID) to exit. If it is still there we
REM go on: the swap just fails and the old app runs again.
set /a "_w=0"
:wait_pid_loop
tasklist /FI "PID eq %AOI_RESTART_PID%" /NH 2>nul | find "%AOI_RESTART_PID%" >nul
if errorlevel 1 goto :eof
set /a "_w+=1"
if %_w% geq 15 (
    call :log "old app still running after 15 s, going on"
    goto :eof
)
ping -n 2 127.0.0.1 >nul
goto wait_pid_loop

:ren_retry
REM ren_retry SRC DST - rename a folder, up to 10 tries 1 s apart (a security scan can
REM hold fresh files for a moment). exit /b 0 = done, 1 = gave up.
set /a "_r=0"
:ren_retry_loop
ren "%~1" "%~2" 2>nul
if exist "%~2\" if not exist "%~1\" exit /b 0
set /a "_r+=1"
if %_r% geq 10 exit /b 1
ping -n 2 127.0.0.1 >nul
goto ren_retry_loop

:swap
REM Both present = the rollback above could not run; leave things as they are.
if exist "app\.boot_pending" if exist "app.old\" goto :eof
if exist "app.old\" rd /s /q "app.old"
REM Could not clear the old backup (AV / open handle): try again next run.
if exist "app.old\" (
    call :log "swap skipped, cannot clear app.old"
    goto :eof
)
call :ren_retry app app.old
if errorlevel 1 (
    call :log "swap failed, cannot rename app, running the current app"
    goto :eof
)
call :ren_retry app.new app
if errorlevel 1 (
    call :ren_retry app.old app
    call :log "swap failed, cannot rename app.new, put the old app back"
    goto :eof
)
type nul > "app\.boot_pending"
call :log "swapped"
goto :eof

:rollback
call :log "boot_pending found, the new version never reached its window, rolling back"
if exist "app.bad\" rd /s /q "app.bad"
if exist "app.bad\" (
    call :log "rollback skipped, cannot clear app.bad"
    goto :eof
)
call :ren_retry app app.bad
if errorlevel 1 (
    call :log "rollback failed, cannot rename app"
    goto :eof
)
call :ren_retry app.old app
if errorlevel 1 (
    call :ren_retry app.bad app
    call :log "rollback failed, cannot restore app.old, kept the current app"
    goto :eof
)
copy /y "app.bad\VERSION" "%ROOT%\update_bad.txt" >nul 2>nul
REM What the bad version staged would only bring the same problem back.
if exist "app.new\" rd /s /q "app.new"
call :log "rolled back to the previous app"
goto :eof

:booting
REM The new version stamps its PID into .boot_pending as soon as it starts. If that
REM PID is still a running python, the new version is just slow to load (the user
REM launched again meanwhile): do not roll it back and do not swap under it.
set "BPID="
set /p BPID=<"app\.boot_pending"
if not defined BPID goto :eof
tasklist /FI "PID eq %BPID%" /NH 2>nul | find /i "python" >nul
if errorlevel 1 goto :eof
set "BOOTING=1"
call :log "new version still starting (pid %BPID%), no rollback"
goto :eof
