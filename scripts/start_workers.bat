@echo off
chcp 65001 >nul
cd /d "%~dp0.."
call scripts\start_atie_engine.bat
call scripts\start_ml_engine.bat
call scripts\start_vision_engine.bat
