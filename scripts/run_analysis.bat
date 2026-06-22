@echo off

setlocal enabledelayedexpansion

set ARGS=%*

if "%ARGS%"=="" (
    echo.
    echo ========================================
    echo App Judge - Analysis Runner
    echo ========================================
    echo.
    echo Usage:
    echo   run_analysis.bat output_dir              - Analyze single app
    echo   run_analysis.bat --batch                  - Analyze all apps in data/apps.json
    echo   run_analysis.bat --batch --model both     - Use both GPT and Gemini
    echo.
    exit /b 1
)

python -m app_judge.controllers.main_controller %ARGS%

endlocal
