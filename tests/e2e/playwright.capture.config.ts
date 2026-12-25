import { defineConfig } from "@playwright/test";

/** The capture proof only (scripts/e2e_capture_check.py): no report, trace, video or retry. */
export default defineConfig({
  testDir: "./capture-check",
  outputDir: process.env.E2E_CAPTURE_OUTPUT ?? "./test-results",
  reporter: "line",
  retries: 0,
  workers: 1,
});
