// Node creates an isolated profile and checks the listener after Electron has exited.
const { mkdtempSync, rmSync } = require("node:fs");
const { tmpdir } = require("node:os");
const path = require("node:path");
const { runElectron } = require("./run.cjs");
const assert = require("node:assert/strict");

async function main() {
  const dir = mkdtempSync(path.join(tmpdir(), "retailos-smoke-"));
  const child = runElectron([path.join(__dirname, "smoke-window.cjs")], {
    env: { ...process.env, RETAILOS_DATA_DIR: dir, RETAILOS_PORT: "0" },
    stdio: ["ignore", "pipe", "inherit"], windowsHide: true,
  });
  let output = "";
  child.stdout.on("data", chunk => { output += chunk; });
  const timer = setTimeout(() => child.kill(), 55000);
  try {
    const code = await new Promise((resolve, reject) => {
      child.once("error", reject);
      child.once("close", resolve);
    });
    assert.equal(code, 0, output);
    const match = output.match(/SMOKE_READY (http:\/\/127\.0\.0\.1:\d+)/);
    assert.ok(match, "Renderer did not confirm backend readiness");
    await assert.rejects(fetch(match[1] + "/api/health", { signal: AbortSignal.timeout(2000) }));
    console.log("Desktop enrolled the owner, checked storage, signed in and out, opened user management and released its listener.");
  } finally {
    clearTimeout(timer);
    rmSync(dir, { recursive: true, force: true, maxRetries: 5, retryDelay: 250 });
  }
}

main().catch(err => { console.error(err); process.exitCode = 1; });
