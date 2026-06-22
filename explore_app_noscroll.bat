@echo off
echo ========================================
echo APP JUDGE - App Exploration (No Scroll)
echo ========================================
echo.
echo This script uses dynamic interval exploration:
echo - DroidBot starts immediately (no initial delay)
echo - First action will be KillAppEvent (app will close)
echo - You can manually open the app and login
echo - Each user interaction pauses DroidBot for 5 seconds
echo - After 5 seconds of no interaction, DroidBot continues
echo.

if "%~1"=="" (
    echo Usage: explore_app_noscroll.bat ^<apk_path^> [output_name]
    echo Example: explore_app_noscroll.bat apks\PTSDcoach.apk ptsdcoach
    exit /b 1
)

set APK_PATH=%~1
set APK_NAME=%~n1
set OUTPUT_NAME=%~2
if "%OUTPUT_NAME%"=="" set OUTPUT_NAME=%APK_NAME%
set OUTPUT_DIR=output\%OUTPUT_NAME%_exploration

echo APK: %APK_NAME%
echo Output: %OUTPUT_DIR%
echo.

echo Checking device connection...
adb devices | findstr "device" >nul
if %ERRORLEVEL% NEQ 0 (
    echo ERROR: No Android device or emulator detected!
    echo Start your emulator or connect a device first.
    exit /b 1
)
echo Device connected.


echo.
echo ========================================
echo STARTING EXPLORATION
echo ========================================
echo.
echo IMPORTANT: The app will close immediately (KillAppEvent).
echo After it closes:
echo 1. Manually tap the app icon to reopen it
echo 2. Complete login/registration (each tap pauses DroidBot for 5 seconds)
echo 3. After 5 seconds of no interaction, DroidBot takes over
echo 4. You can intervene anytime - each tap gives you another 5 seconds
echo.

mkdir "%OUTPUT_DIR%" 2>nul

set NO_SCROLL=1

python -m droidbot -a "%APK_PATH%" -o "%OUTPUT_DIR%" -policy dfs_greedy -count 999 -interval 5 -timeout 1800 -keep_env -keep_app -grant_perm -is_emulator

echo.
echo ========================================
echo EXPLORATION COMPLETE
echo ========================================
echo.
echo Results saved to: %OUTPUT_DIR%
echo.
echo Next steps:
echo 1. Generate quick report (no LLM): python -m app_judge %OUTPUT_DIR% --no-llm
echo 2. Open report, check navigation tab for screens visited
echo 3. Manually walk through same screens with Google Accessibility Scanner
echo 4. Run full analysis: python -m app_judge %OUTPUT_DIR% --model gpt --scanner scanner_results/%OUTPUT_NAME%/
echo.

pause