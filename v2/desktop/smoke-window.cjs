const { app } = require("electron");
const path = require("node:path");
const assert = require("node:assert/strict");
const { launch } = require("./workspace.cjs");

app.setPath("userData", path.join(process.env.RETAILOS_DATA_DIR, "profile"));
function fail(err) {
  console.error(err);
  process.exitCode = 1;
  app.quit();
}

launch({ show: false, onFailure: fail }).then(async ({ window, origin }) => {
  const contents = window.webContents;
  const result = await contents.executeJavaScript(`(async () => {
    async function ready() {
      for (let i = 0; i < 100; i++) {
        if (document.querySelector("h2")?.textContent === "Workspace ready") return;
        await new Promise(resolve => setTimeout(resolve, 50));
      }
      throw Error("Readiness did not render");
    }
    await ready();
    document.querySelector("button").click();
    await new Promise(resolve => setTimeout(resolve, 50));
    await ready();
    return { text: document.body.innerText, reads: performance.getEntriesByType("resource")
      .filter(e => new URL(e.name).pathname === "/api/ready").length };
  })()`);
  assert.match(result.text, /SQLite · schema 1/);
  assert.match(result.text, /DuckDB · connected/);
  assert.ok(result.reads >= 2);
  console.log("SMOKE_READY " + origin);
  window.close();
}).catch(fail);
