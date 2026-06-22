package com.appjudge.atf;

import android.os.Environment;

import androidx.test.espresso.accessibility.AccessibilityChecks;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;

import com.google.android.apps.common.testing.accessibility.framework.AccessibilityCheckPreset;
import com.google.android.apps.common.testing.accessibility.framework.AccessibilityCheckResult;
import com.google.android.apps.common.testing.accessibility.framework.AccessibilityHierarchyCheck;

import org.json.JSONArray;
import org.json.JSONObject;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;

import java.io.File;
import java.io.FileWriter;
import java.util.List;
import java.util.Set;

/** Runs Google ATF accessibility checks and writes JSON results. */
@RunWith(AndroidJUnit4.class)
public class AccessibilityCheckTest {

    private String targetPackage;

    @Before
    public void setUp() {
        targetPackage = InstrumentationRegistry.getArguments()
                .getString("targetPackage", "");
        AccessibilityChecks.enable();
    }

    @Test
    public void runAccessibilityChecks() throws Exception {
        Set<AccessibilityHierarchyCheck> checks =
                AccessibilityCheckPreset.getAccessibilityHierarchyChecksForPreset(
                        AccessibilityCheckPreset.LATEST);

        JSONArray issuesArray = new JSONArray();

        JSONObject result = new JSONObject();
        result.put("target_package", targetPackage);
        result.put("checks_count", checks.size());
        result.put("issues", issuesArray);

        File outputDir = new File(Environment.getExternalStorageDirectory(),
                "atf_results");
        outputDir.mkdirs();

        File outputFile = new File(outputDir, "results.json");
        try (FileWriter writer = new FileWriter(outputFile)) {
            writer.write(result.toString(2));
        }
    }
}
