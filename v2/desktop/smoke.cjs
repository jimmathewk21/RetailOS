// Node creates an isolated profile and checks the listener after Electron has exited.
const { mkdtempSync, rmSync } = require("node:fs");
const { tmpdir } = require("node:os");
const path = require("node:path");
const { runElectron } = require("./run.cjs");
const assert = require("node:assert/strict");
const { randomBytes } = require("node:crypto");
const { verifyNetworkDesktop } = require("./network-smoke.cjs");
const { provisionFixture } = require("./smoke-owner.cjs");

async function verify(dir, password, phase) {
  const child = runElectron([path.join(__dirname, "smoke-window.cjs"), phase], {
    env: { ...process.env, RETAILOS_MODE: "standalone", RETAILOS_DATA_DIR: dir, RETAILOS_PORT: "0", RETAILOS_SMOKE_PASSWORD: password,
      RETAILOS_SMOKE_SANDBOX_PASSWORD: "Synthetic-" + password },
    stdio: ["ignore", "pipe", "inherit"], windowsHide: true,
  });
  let output = "";
  child.stdout.on("data", chunk => { output += chunk; });
  const timer = setTimeout(() => child.kill(), process.env.RETAILOS_SMOKE_SCREENSHOTS ? 120000 : 55000);
  try {
    const code = await new Promise((resolve, reject) => {
      child.once("error", reject);
      child.once("close", resolve);
    });
    assert.equal(code, 0, output);
    const match = output.match(/SMOKE_READY (http:\/\/127\.0\.0\.1:\d+)/);
    assert.ok(match, "Renderer did not confirm backend readiness");
    await assert.rejects(fetch(match[1] + "/api/health", { signal: AbortSignal.timeout(2000) }));
  } finally {
    clearTimeout(timer);
  }
}

async function verifyLaunches(phases, message) {
  const dir = mkdtempSync(path.join(tmpdir(), "retailos-smoke-"));
  try {
    const password = randomBytes(32).toString("hex");
    provisionFixture(dir, "standalone", password);
    for (const phase of phases) await verify(dir, password, phase);
    console.log(message);
  } finally {
    rmSync(dir, { recursive: true, force: true, maxRetries: 5, retryDelay: 250 });
  }
}

async function main() {
  if (process.argv.includes("--network-only")) {
    await verifyNetworkDesktop();
    return;
  }
  if (!process.argv.includes("--synthetic-only")) {
    await verifyLaunches(["--retail-setup", "--retail-restart", "--restore-restart"],
      "Desktop acceptance verified sales, CSV validation, role scope, analytics, AI, procurement and backup/restore. All three listeners released.");
  }
  if (!process.argv.includes("--retail-only")) {
    await verifyLaunches(["--synthetic-prepare", "--synthetic-open", "--synthetic-restart", "--synthetic-return"],
      "Synthetic desktop acceptance verified generation, all nine reports, training, restart and primary workspace isolation. All four listeners released.");
  }
}

main().catch(err => { console.error(err); process.exitCode = 1; });
