@echo off
rem PC Fit by Zéléphyr - fabrique l'exe puis l'installateur (version 0.4)
rem Double-cliquer dessus. Il doit être dans le même dossier que maintenance.py.
chcp 65001 >nul
cd /d "%~dp0"

rem --- Quel Python utiliser : le lanceur « py » s'il existe, sinon « python » ---
set "PY=python"
where py >nul 2>nul && set "PY=py"

echo.
echo === 1/3  Installation de PyInstaller ===
%PY% -m pip install --upgrade "pyinstaller>=6.21"
if errorlevel 1 goto erreur

echo.
echo === 2/3  Fabrication de l'exe (1 à 2 minutes) ===
%PY% -m PyInstaller --noconfirm --clean pcfit.spec
if errorlevel 1 goto erreur

echo.
echo === 3/3  Fabrication de l'installateur ===
set "ISCC="
rem Si Inno Setup n'est pas trouvé, enlever « rem » et écrire son chemin ici :
rem set "ISCC=D:\Logiciels\Inno Setup 7\ISCC.exe"
rem 1) les dossiers habituels
for %%D in ("%ProgramFiles(x86)%\Inno Setup 6" "%ProgramFiles%\Inno Setup 6" "%LOCALAPPDATA%\Programs\Inno Setup 6" "%ProgramFiles(x86)%\Inno Setup 7" "%ProgramFiles%\Inno Setup 7" "%LOCALAPPDATA%\Programs\Inno Setup 7") do (
    if not defined ISCC if exist "%%~D\ISCC.exe" set "ISCC=%%~D\ISCC.exe"
)
rem 2) sinon, les mêmes dossiers sur les autres disques (D:, E:, ...)
for %%L in (C D E F G H I J K L M N O P Q R S T U V W X Y Z) do (
    for %%V in (7 6) do (
        if not defined ISCC if exist "%%L:\Program Files (x86)\Inno Setup %%V\ISCC.exe" set "ISCC=%%L:\Program Files (x86)\Inno Setup %%V\ISCC.exe"
        if not defined ISCC if exist "%%L:\Program Files\Inno Setup %%V\ISCC.exe" set "ISCC=%%L:\Program Files\Inno Setup %%V\ISCC.exe"
    )
)
rem 3) sinon, on demande à Windows où Inno Setup a été installé (n'importe quel disque)
if not defined ISCC for /f "usebackq delims=" %%P in (`powershell -NoProfile -Command "Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*','HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*','HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*' -ErrorAction SilentlyContinue | Where-Object { $_.PSChildName -like 'Inno Setup*' -and $_.InstallLocation } | ForEach-Object { Join-Path $_.InstallLocation 'ISCC.exe' } | Where-Object { Test-Path $_ } | Select-Object -First 1"`) do set "ISCC=%%P"
rem 4) sinon, s'il est dans le PATH
if not defined ISCC for /f "delims=" %%P in ('where ISCC.exe 2^>nul') do if not defined ISCC set "ISCC=%%P"
if not defined ISCC (
    echo Inno Setup est introuvable. L'exe est quand même prêt dans dist\PC Fit.
    echo Installez Inno Setup, puis relancez construire.bat.
    goto fin
)
"%ISCC%" installateur.iss
if errorlevel 1 goto erreur

echo.
echo === Terminé ! ===
echo L'installateur est dans le dossier Installateur.
goto fin

:erreur
echo.
echo *** Quelque chose s'est mal passé. Copiez les lignes rouges ou les
echo *** dernières lignes ci-dessus et envoyez-les à Claude.

:fin
echo.
pause
