@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 房间出口：让 iPhone / 别的设备借用这台电脑进 10.x 房间
echo 前提：这台电脑已经在房间里（TAP 网卡拿到 10.x 地址）
echo.
python room_egress.py --verbose
pause
