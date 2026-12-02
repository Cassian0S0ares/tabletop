@echo off
rem Sobe o Tabletop em desenvolvimento (Windows).
rem Uso: run.bat [porta]     (padrao: 8000)
setlocal
cd /d "%~dp0"

set "PORT=%~1"
if "%PORT%"=="" set "PORT=8000"

rem 1) Python
where python >nul 2>nul
if errorlevel 1 (
  echo Python 3.12+ nao encontrado. Instale-o e tente de novo.
  exit /b 1
)

rem 2) Ambiente virtual
if not exist ".venv\Scripts\python.exe" (
  echo ^>^> Criando ambiente virtual ^(.venv^)...
  python -m venv .venv || exit /b 1
)
set "VPY=.venv\Scripts\python.exe"

rem 3) Dependencias (reinstala so quando o requirements.txt muda)
set "STAMP=.venv\.requirements.stamp"
set "NEED_INSTALL="
if not exist "%STAMP%" set "NEED_INSTALL=1"
if not defined NEED_INSTALL (
  for /f %%i in ('powershell -NoProfile -Command "if ((Get-Item requirements.txt).LastWriteTime -gt (Get-Item '%STAMP%').LastWriteTime) { 1 }"') do set "NEED_INSTALL=1"
)
if defined NEED_INSTALL (
  echo ^>^> Instalando dependencias...
  "%VPY%" -m pip install -q --upgrade pip || exit /b 1
  "%VPY%" -m pip install -q -r requirements.txt || exit /b 1
  type nul > "%STAMP%"
)

rem 4) Configuracao (.env)
if not exist ".env" (
  echo ^>^> Criando .env a partir de .env.example ^(modo desenvolvimento, banco SQLite local^)...
  powershell -NoProfile -Command "$l = (Get-Content .env.example -Encoding UTF8) -replace '^DATABASE_URL=.*','DATABASE_URL='; [IO.File]::WriteAllLines((Join-Path (Get-Location) '.env'), $l)"
  echo    Para usar o Supabase, edite o .env e preencha DATABASE_URL com a senha do banco.
) else (
  findstr /R /C:"^DATABASE_URL=.*YOUR-DATABASE-PASSWORD" ".env" >nul 2>nul
  if not errorlevel 1 (
    echo O .env ainda tem [YOUR-DATABASE-PASSWORD] no DATABASE_URL.
    echo Troque pela senha do banco, ou deixe DATABASE_URL vazio para usar SQLite local.
    exit /b 1
  )
)

rem 5) Banco e servidor
echo ^>^> Aplicando migracoes...
"%VPY%" manage.py migrate --noinput || exit /b 1

echo ^>^> Tabletop em http://localhost:%PORT%/   ^(Ctrl+C para parar^)
"%VPY%" manage.py runserver 0.0.0.0:%PORT%
endlocal
