#!/usr/bin/env python3
"""
App Judge - ATF Runner

Python wrapper for running Google Accessibility Test Framework checks
on Android devices via ADB instrumentation tests.
"""

import os
import json
import logging
import subprocess
import time
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

ATF_TEST_PACKAGE = "com.appjudge.atf.test"
ATF_RUNNER = "androidx.test.runner.AndroidJUnitRunner"
ATF_RESULTS_DIR = "/sdcard/atf_results"


class ATFRunner:
    """Runs Google ATF accessibility checks on an Android device."""

    def __init__(self, adb_path: str = "adb", device_serial: str = None):
        self.adb_path = adb_path
        self.device_serial = device_serial
        self._base_cmd = [adb_path]
        if device_serial:
            self._base_cmd.extend(["-s", device_serial])

    def run_atf_check(self, package_name: str, output_dir: str) -> Optional[Dict]:
        """
        Run ATF accessibility check on the currently displayed screen.

        Args:
            package_name: Package name of the app under test
            output_dir: Local directory to save results

        Returns:
            Dict with ATF results or None on failure
        """
        try:

            self._adb_shell(f"mkdir -p {ATF_RESULTS_DIR}")


            cmd = self._base_cmd + [
                "shell", "am", "instrument",
                "-w",
                "-e", "targetPackage", package_name,
                f"{ATF_TEST_PACKAGE}/{ATF_RUNNER}"
            ]

            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=60
            )

            if result.returncode != 0:
                logger.warning(f"ATF test returned non-zero: {result.stderr}")


            os.makedirs(output_dir, exist_ok=True)
            local_results = os.path.join(output_dir, "atf_results.json")

            pull_cmd = self._base_cmd + [
                "pull", f"{ATF_RESULTS_DIR}/results.json", local_results
            ]
            subprocess.run(pull_cmd, capture_output=True, timeout=30)

            if os.path.exists(local_results):
                with open(local_results, 'r', encoding='utf-8') as f:
                    return json.load(f)
            else:
                logger.warning("ATF results file not found on device")
                return None

        except subprocess.TimeoutExpired:
            logger.error("ATF test timed out")
            return None
        except Exception as e:
            logger.error(f"Error running ATF check: {e}")
            return None

    def run_full_scan(self, package_name: str, output_dir: str,
                      screenshot_states: List[Dict] = None) -> Dict:
        """
        Run ATF checks across multiple screen states.

        Args:
            package_name: App package name
            output_dir: Output directory for results
            screenshot_states: List of state dicts with state info

        Returns:
            Dict with aggregated ATF results
        """
        all_issues = []
        screens_checked = 0

        if not screenshot_states:

            result = self.run_atf_check(package_name, output_dir)
            if result:
                return result
            return {"issues": [], "screens_checked": 0}

        for state in screenshot_states:
            screens_checked += 1
            result = self.run_atf_check(package_name, output_dir)
            if result and "issues" in result:
                for issue in result["issues"]:
                    issue["screen_state"] = state.get("state_id", f"screen_{screens_checked}")
                all_issues.extend(result["issues"])

            time.sleep(1)

        return {
            "issues": all_issues,
            "screens_checked": screens_checked,
            "total_issues": len(all_issues)
        }

    def check_atf_installed(self) -> bool:
        """Check if ATF test APK is installed on device."""
        try:
            output = self._adb_shell(f"pm list packages {ATF_TEST_PACKAGE}")
            return ATF_TEST_PACKAGE in output
        except Exception:
            return False

    def _adb_shell(self, command: str) -> str:
        """Run an ADB shell command."""
        cmd = self._base_cmd + ["shell", command]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        return result.stdout.strip()
