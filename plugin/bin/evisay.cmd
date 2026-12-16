@echo off
rem Run the evisay CLI with Evisay's venv from PowerShell or cmd on Windows. Claude Code itself (hooks, its Bash
rem tool) uses bin/evisay in Git Bash; this is for typing evisay commands yourself, e.g. evisay secret set.
setlocal
set "PLUGIN_ROOT=%~dp0.."
rem The home folder, as paths.home() finds it (formerly Assay: ~\.assay is used in place, never copied).
set "QA_HOME=%USERPROFILE%\.evisay"
if not exist "%USERPROFILE%\.evisay\config.yml" if not exist "%USERPROFILE%\.evisay\data" if exist "%USERPROFILE%\.assay" set "QA_HOME=%USERPROFILE%\.assay"
if defined ASSAY_HOME set "QA_HOME=%ASSAY_HOME%"
if defined EVISAY_HOME set "QA_HOME=%EVISAY_HOME%"
set "PY=%QA_HOME%\venv\Scripts\python.exe"
if not exist "%PY%" (
  echo {"ok": false, "error": {"code": "unavailable", "message": "Evisay is not installed yet: run /evisay:setup in Claude Code"}}
  exit /b 1
)
set "PYTHONUTF8=1"
if defined PYTHONPATH (set "PYTHONPATH=%PLUGIN_ROOT%;%PYTHONPATH%") else (set "PYTHONPATH=%PLUGIN_ROOT%")
"%PY%" -m evisay %*
exit /b %ERRORLEVEL%
