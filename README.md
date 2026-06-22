# App Judge

> Automated mobile app quality assessment via hybrid algorithmic + LLM analysis.

[Read the dissertation (PDF)](docs/App_Judge_Dissertation.pdf) · [Download the demo video (51 MB)](docs/demo.mp4)

<!--
  ─── INLINE VIDEO PLAYER ───
  GitHub only renders <video> tags whose src is on its user-attachments CDN
  (https://github.com/user-attachments/assets/UUID). To get the inline player,
  edit this README in the GitHub web editor and drag-drop docs/demo.mp4 into
  the editor on the line below — GitHub uploads it and inserts a working
  <video> tag automatically.
-->

## Overview

App Judge is the final-year BSc Computer Science dissertation project of Michael Alelegn at King's College London (2026). It evaluates Android applications across five quality dimensions — accessibility, navigation, visual design, content quality, and user experience — by combining a deterministic algorithmic pipeline with a structured LLM analysis stage.

The system drives an Android emulator using a modified [DroidBot](https://github.com/honeynet/droidbot) exploration engine, captures screenshots and view hierarchies, runs algorithmic checks (contrast ratios, touch target sizes, navigation structure), and feeds the extracted evidence to an LLM that interprets findings, flags semantic issues, and produces an interactive HTML report.

The core thesis contribution is the hybrid architecture: deterministic algorithms produce precise measurements that pure LLM approaches cannot reliably make, while the LLM stage adds the semantic interpretation that pure algorithmic tools (like Google Accessibility Scanner) cannot.

## Research Questions

- **RQ1** — Can a hybrid algorithmic + LLM system produce meaningful multi-dimensional quality assessments for Android apps?
- **RQ2** — What does the algorithmic pipeline detect that LLM-only misses, and vice versa? How does the combined output compare to Google Accessibility Scanner?
- **RQ3** — How consistent are the assessments across repeated runs and across LLM providers?

## Evaluation

The system was evaluated on **30 Android apps across 5 categories** (mental health, fitness, cooking, education, productivity), benchmarked against Google Accessibility Scanner as a deterministic baseline, with three human evaluators independently scoring a 10-app subset against the system's outputs. Consistency was measured across repeated runs and across two LLM providers (OpenAI GPT and Google Gemini). Full methodology, results, and discussion are in [the dissertation PDF](docs/App_Judge_Dissertation.pdf).

## Dissertation

The full dissertation — *"App Judge: Automated Quality Assessment for Mobile Applications Using Hybrid Algorithmic and LLM-Based Methods"* — is in [`docs/App_Judge_Dissertation.pdf`](docs/App_Judge_Dissertation.pdf). Submitted in partial fulfilment of the BSc Computer Science degree at King's College London (module 6CCS3PRJ), supervised by Dr Mohammadreza Mousavi.

## Acknowledgements

This work builds on:

- **DroidBot** (Li et al., ICSE-C 2017) — base exploration framework
- **AutoDroid** (Wen et al., MobiCom 2024) — LLM-guided exploration lineage
- **Google Accessibility Scanner** — used as the deterministic comparison baseline (not replicated)

## License

MIT — see [LICENSE](LICENSE). APKs evaluated by the system (not included in this repository) and any Google Accessibility Scanner outputs remain the property of their respective owners.

---

## Setup Guide

Clone the repository:

```cmd
git clone https://github.com/mmokin/AppJudge.git
cd AppJudge
```

### 1. Prerequisites

- Windows with Anaconda or Miniconda.
- Android Studio emulator, or a connected Android device.
- `adb` on your Windows `PATH` (`adb devices` must work).
- Use a consistent emulator/device configuration across apps if you want scores
  to be comparable. Touch-target measurements depend on display density.
- An APK file to test.
- An OpenAI key for `--model gpt`, or a Gemini key for `--model gemini`.
- Optional: Google Accessibility Scanner installed on the emulator/device for Scanner comparison.

### 2. Create the Conda environment

Use `appjudge` as the Conda environment name. The root `requirements.txt`
contains both App Judge analysis dependencies and DroidBot exploration
dependencies.

```cmd
conda create -n appjudge python=3.10 -y
conda activate appjudge
pip install -r requirements.txt
```

Check the environment:

```cmd
python -c "import openai, google.generativeai, androguard, yaml, requests, treelib, cv2, sklearn, PIL, networkx, pandas, textstat, google_play_scraper; print('App Judge environment OK')"
```

### 3. Start Android and prepare DroidBot

Start and unlock the emulator/device, then check:

```cmd
adb devices
```

If this is the first run on that emulator/device, run:

```cmd
setup_droidbot.bat
```

When prompted, enable the DroidBot accessibility service in Android Settings.

### 4. Add an APK

Create the local APK folder and copy your APK into it:

```cmd
if not exist apks mkdir apks
copy C:\path\to\your-app.apk apks\myapp.apk
```

Use a short lowercase app name such as `myapp`; it is used in output folder names.

### 5. Set API keys

In Command Prompt:

```cmd
set OPENAI_API_KEY=sk-your-key-here
set GEMINI_API_KEY=your-gemini-key-here
```

In PowerShell:

```powershell
$env:OPENAI_API_KEY="sk-your-key-here"
$env:GEMINI_API_KEY="your-gemini-key-here"
```

Only set the provider key you plan to use. Scanner comparison uses OpenAI for the discrepancy judge.

### 6. Explore one APK

Run:

```cmd
explore_app.bat apks\myapp.apk myapp
```

This writes DroidBot output to:

```text
output\myapp_exploration\
```

The app may close at the start. Reopen it manually, handle login/paywalls if needed, then leave it for DroidBot to continue.

### 7. Run App Judge analysis

GPT:

```cmd
python -m app_judge "output\myapp_exploration" --model gpt --category default
```

Gemini:

```cmd
python -m app_judge "output\myapp_exploration" --model gemini --category default
```

Useful categories are `default`, `productivity`, `mental_health`, `fitness`, `cooking`, and `education`.

If density auto-detection is not available or you need a fixed emulator setup, add `--density 420`.

For a no-API preview report:

```cmd
python -m app_judge "output\myapp_exploration" --no-llm
```

Main outputs are:

```text
analysis_runs\myapp\app_judge_report.html
analysis_runs\myapp\quality_metrics.json
data_bank\runs\...
```

Open the HTML report in a browser.

When an API key is set and the APK package name is available, App Judge also tries to fetch Google Play metadata and reviews for the Play Store comparison tab. If that network fetch fails, the core report still runs.

### 8. Optional: Google Accessibility Scanner comparison

For best screen matching, explore without forced scrolling:

```cmd
explore_app_noscroll.bat apks\myapp.apk myapp
python -m app_judge "output\myapp_exploration" --no-llm
```

Use the no-LLM report to see which screens DroidBot visited. Then manually walk through the same screens with Google Accessibility Scanner.

Create a folder for Scanner output:

```text
scanner_results\myapp\
```

If the folder does not exist:

```cmd
mkdir scanner_results\myapp
```

Save Scanner files there using matching names:

```text
scanner_results\myapp\report1.txt
scanner_results\myapp\screen1.png
scanner_results\myapp\report2.txt
scanner_results\myapp\screen2.png
...
```

Then run:

```cmd
python -m app_judge "output\myapp_exploration" --model gpt --category default --scanner "scanner_results\myapp"
```

Scanner comparison adds:

```text
analysis_runs\myapp\comparison_results.json
```

and a Scanner comparison tab in `app_judge_report.html`.

### 9. Included submission samples

This submission folder includes two completed sample App Judge analysis runs:

```text
analysis_runs\artly\
analysis_runs\ptsdcoach\
```

Open each `app_judge_report.html` file in a browser to inspect the sample report.
The full DroidBot exploration folders for these apps are not included because
they are large generated outputs; new exploration output will be regenerated
under `output` when `explore_app.bat` is run.
Raw Accessibility Scanner exports are also omitted for size; the generated
scanner comparison results are included in the sample `analysis_runs` folders.

The copied test suite also uses a small local report fixture:

```text
analysis_runs\absworkout\
```

This fixture is included so the tests run without downloading external artefacts.

The `apks`, `output`, and `scanner_results` folders are intentionally present as empty working folders. Put APKs in `apks`, DroidBot exploration output will be written under `output`, and optional Accessibility Scanner exports can be placed under `scanner_results`.

### 10. Run tests

After installing `requirements.txt`, run:

```cmd
pytest app_judge\tests droidbot\tests
```
