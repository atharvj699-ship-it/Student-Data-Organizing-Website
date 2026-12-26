@echo off
title GITM Student Management System

cd /d "C:\Users\ADMIN\Desktop\student project atharv\main project\gitm_student_app"

call .venv\Scripts\activate.bat

if "%SECRET_KEY%"=="" (
    echo SECRET_KEY is not available.
    pause
    exit /b
)

start "GITM Flask Server" /min cmd /c "cd /d C:\Users\ADMIN\Desktop\student project atharv\main project\gitm_student_app && call .venv\Scripts\activate.bat && python app.py"

timeout /t 5 /nobreak >nul

start "" http://127.0.0.1:5000/login
start "" http://127.0.0.1:5000/student/register
start "" http://127.0.0.1:5000/admin/student-codes

exit