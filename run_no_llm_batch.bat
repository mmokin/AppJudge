@echo off
setlocal enabledelayedexpansion

echo ========================================
echo APP JUDGE - No-LLM Batch Analysis
echo ========================================
echo.
echo Runs no-LLM analysis on every exploration folder
echo in output\ and writes an index page in "NoLLM output"
echo with links to each generated report in analysis_runs\.
echo.

set OUTPUT_PARENT=output
set FINAL_DIR=NoLLM output
set RUNS_PARENT=analysis_runs

if not exist "%OUTPUT_PARENT%" (
    echo ERROR: %OUTPUT_PARENT% folder not found.
    exit /b 1
)

set TOTAL=0
for /d %%D in ("%OUTPUT_PARENT%\*_exploration*") do (
    if exist "%%D\utg.js" set /a TOTAL+=1
)

if %TOTAL% EQU 0 (
    echo ERROR: No exploration folders containing utg.js were found in %OUTPUT_PARENT%.
    exit /b 1
)

echo Found %TOTAL% exploration folders to analyse.
echo.

set CURRENT=0
set SUCCESS=0
set FAILED=0

if not exist "%FINAL_DIR%" mkdir "%FINAL_DIR%"
set INDEX_FILE=%FINAL_DIR%\index.html

> "%INDEX_FILE%" echo ^<!DOCTYPE html^>
>> "%INDEX_FILE%" echo ^<html^>^<head^>^<meta charset="utf-8"^>^<title^>App Judge - No-LLM Reports^</title^>
>> "%INDEX_FILE%" echo ^<style^>body{font-family:sans-serif;max-width:800px;margin:2em auto;padding:0 1em;}h1{border-bottom:2px solid #333;}ul{line-height:1.8;}a{text-decoration:none;color:#0066cc;}a:hover{text-decoration:underline;}^</style^>
>> "%INDEX_FILE%" echo ^</head^>^<body^>
>> "%INDEX_FILE%" echo ^<h1^>App Judge - No-LLM Navigation Reports^</h1^>
>> "%INDEX_FILE%" echo ^<p^>Click any report below to view its navigation graph and screenshots.^</p^>
>> "%INDEX_FILE%" echo ^<ul^>

for /d %%D in ("%OUTPUT_PARENT%\*_exploration*") do (
    if exist "%%D\utg.js" (
        set /a CURRENT+=1
        set FOLDER_NAME=%%~nxD
        set APP_SLUG=!FOLDER_NAME:_exploration=!
        echo ----------------------------------------
        echo [!CURRENT! of %TOTAL%] Analysing: !FOLDER_NAME!
        echo ----------------------------------------

        python -m app_judge "%%D" --no-llm
        if !ERRORLEVEL! EQU 0 (
            set /a SUCCESS+=1
            echo OK: !FOLDER_NAME!
            >> "%INDEX_FILE%" echo ^<li^>^<a href="..\%RUNS_PARENT%\!APP_SLUG!\!APP_SLUG!_navigation.html"^>!APP_SLUG!^</a^>^</li^>
        ) else (
            set /a FAILED+=1
            echo FAIL: !FOLDER_NAME!
            >> "%INDEX_FILE%" echo ^<li^>!APP_SLUG! ^(failed^)^</li^>
        )
        echo.
    )
)

>> "%INDEX_FILE%" echo ^</ul^>
>> "%INDEX_FILE%" echo ^</body^>^</html^>

echo ========================================
echo BATCH ANALYSIS COMPLETE
echo ========================================
echo Successful: %SUCCESS%
echo Failed:     %FAILED%
echo Total:      %TOTAL%
echo.
echo Reports are in analysis_runs\^<app^>\^<app^>_navigation.html for each app.
echo Open this index page to navigate them all:
echo   %INDEX_FILE%
echo.
pause
