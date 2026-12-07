/** Browser journeys against a real server: tests/web_e2e_server.py serves web/dist with
 * in-memory storage and a scripted game master. Build first (`npm run build`). The scripted
 * GM answers in order, so the journeys run one at a time, in file order, without retries. */
import { defineConfig } from "@playwright/test";

const PORT = 8766;

export default defineConfig({
  testDir: "e2e",
  workers: 1,
  fullyParallel: false,
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  outputDir: "test-results",
  reporter: [["list"]],
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    browserName: "chromium",
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
  },
  webServer: {
    command: `uv run python ../tests/web_e2e_server.py --port ${PORT}`,
    url: `http://127.0.0.1:${PORT}/`,
    reuseExistingServer: false,
    timeout: 90_000,
  },
});
