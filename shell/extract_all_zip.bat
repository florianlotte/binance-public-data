@echo off
SETLOCAL ENABLEDELAYEDEXPANSION

REM Change this if 7z.exe is not in your PATH
SET SEVENZIP=C:\Program Files\7-Zip\7z.exe

echo Searching for zip files...
for /R %%F in (*.zip) do (
    echo Extracting: %%F

    REM Get the directory where the zip is located
    SET "ZIPDIR=%%~dpF"
    REM Remove trailing backslash
    SET "ZIPDIR=!ZIPDIR:~0,-1!"

    REM Extract into the same folder as the zip file
    "%SEVENZIP%" x "%%F" -o"!ZIPDIR!" -y >nul

    if errorlevel 1 (
        echo [ERROR] Failed to extract %%F
    ) else (
        echo [OK] Extracted: %%F
    )
)

echo Done.
