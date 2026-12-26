import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "e2e",
  retries: 0,
  workers: 1,
  timeout: 60000,
  use: {
    launchOptions: { executablePath: process.env.CHROME_PATH },
    baseURL: process.env.WEB_URL || "http://127.0.0.1:5173",
    ignoreHTTPSErrors: true,
    trace: "off",
    screenshot: "off",
    video: "off",
  },
});
