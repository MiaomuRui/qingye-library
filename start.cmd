@echo off
chcp 65001 >nul
echo 正在启动图书管理系统...

:: 启动后端
start "后端 API - 8000" cmd /k "cd /d %~dp0backend && set PATH=%USERPROFILE%\.local\bin;%PATH% && uv run --no-sync uvicorn main:app --host 0.0.0.0 --port 8000"

:: 等待后端启动
timeout /t 2 /nobreak >nul

:: 启动前端
start "前端 - 5173" cmd /k "cd /d %~dp0frontend && set PATH=%USERPROFILE%\.bun\bin;%PATH% && bun run dev"

echo.
echo 服务启动中...
echo 前端地址: http://localhost:5173
echo 后端文档: http://localhost:8000/docs
echo 管理员登录: http://localhost:5173/admin/login
echo.
timeout /t 4 /nobreak >nul
start "" "http://localhost:5173"
