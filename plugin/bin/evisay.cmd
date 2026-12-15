@echo off
rem Run the evisay CLI with Evisay's venv from PowerShell or cmd on Windows. Claude Code itself (hooks, its Bash
rem tool) uses bin/evisay in Git Bash; this is for typing evisay commands yourself, e.g. evisay secret set.
setlocal
set "PLUGIN_ROOT=%~dp0.."
if defined EVISAY_HOME (set "QA_HOME=%EVISAY_HOME%") else (set "QA_HOME=%USERPROFILE%\.evisay")
set "PY=%QA_HOME%\venv\Scripts\python.exe"
if not exist "%PY%" (
  echo {"ok": false, "error": {"code": "unavailable", "message": "Evisay is not installed yet: run /evisay:setup in Claude Code"}}
  exit /b 1
)
set "PYTHONUTF8=1"
if defined PYTHONPATH (set "PYTHONPATH=%PLUGIN_ROOT%;%PYTHONPATH%") else (set "PYTHONPATH=%PLUGIN_ROOT%")
"%PY%" -m evisay %*
exit /b %ERRORLEVEL%
