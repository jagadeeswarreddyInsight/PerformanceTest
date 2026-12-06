@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0CreateUsers.ps1" -TokensOnly
