@echo off
setlocal
pushd "%~dp0" || exit /b 1
if defined PYTHONPATH (
    set "PYTHONPATH=%CD%\backend;%PYTHONPATH%"
) else (
    set "PYTHONPATH=%CD%\backend"
)
if not defined DOTNET_ROOT if exist "%CD%\toolchains\dotnet\9.0\dotnet.exe" set "DOTNET_ROOT=%CD%\toolchains\dotnet\9.0"
if not defined DOTNET_ROOT if exist "%CD%\..\..\..\toolchains\dotnet\9.0\dotnet.exe" set "DOTNET_ROOT=%CD%\..\..\..\toolchains\dotnet\9.0"
set "ARENA_PROBE=import sys, fastapi, uvicorn; raise SystemExit(sys.version_info[:2] != (3, 12))"
if defined SL2_ARENA_PYTHON goto override
set "ARENA_PYTHON=%CD%\.venv\Scripts\python.exe"
if exist "%ARENA_PYTHON%" goto probe_project
goto system_launcher

:probe_project
"%ARENA_PYTHON%" -c "%ARENA_PROBE%" >nul 2>&1
if not errorlevel 1 goto launch

:system_launcher
py -3.12 -c "%ARENA_PROBE%" >nul 2>&1
if not errorlevel 1 goto launch_py
set "ARENA_PYTHON=python"
goto probe

:override
set "ARENA_PYTHON=%SL2_ARENA_PYTHON%"

:probe
"%ARENA_PYTHON%" -c "%ARENA_PROBE%" >nul 2>&1
if errorlevel 1 goto missing

:launch
"%ARENA_PYTHON%" -m sl2_arena.desktop %*
goto done

:launch_py
py -3.12 -m sl2_arena.desktop %*
goto done

:missing
echo Arena requires Python 3.12 with fastapi and uvicorn. Install backend dependencies in .venv or set SL2_ARENA_PYTHON. 1>&2
popd
exit /b 1

:done
set "ARENA_EXIT_CODE=%ERRORLEVEL%"
popd
exit /b %ARENA_EXIT_CODE%
