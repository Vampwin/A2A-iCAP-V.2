@echo off
setlocal
rem Uses an existing environment; never installs software silently.
if defined A2A_PYTHON (
    set "DEMO_PYTHON=%A2A_PYTHON%"
) else if exist "%~dp0.venv\Scripts\python.exe" (
    set "DEMO_PYTHON=%~dp0.venv\Scripts\python.exe"
) else (
    set "DEMO_PYTHON=python"
)
"%DEMO_PYTHON%" "%~dp0launch_demo.py" %*
exit /b %ERRORLEVEL%
