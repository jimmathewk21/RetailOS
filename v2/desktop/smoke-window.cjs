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
    async function waitFor(test) {
      for (let i = 0; i < 200; i++) {
        if (test()) return;
        await new Promise(resolve => setTimeout(resolve, 50));
      }
      throw Error("Expected desktop screen did not render: " + document.body.innerText.slice(0, 300));
    }
    function click(text) {
      const button = [...document.querySelectorAll("button")].find(item => item.textContent === text);
      if (!button) throw Error("Missing control: " + text);
      button.click();
    }
    function fill(name, value) {
      const input = document.querySelector("[name=" + name + "]");
      input.value = value;
    }
    const heading = text => document.querySelector("h1")?.textContent === text;
    const ready = () => document.querySelector("h2")?.textContent === "Workspace ready";
    const password = "Synthetic desktop " + crypto.randomUUID();
    await waitFor(() => heading("Create the owner account"));
    fill("username", "desktop-owner");
    fill("password", password);
    click("Create owner account");
    await waitFor(ready);
    const text = document.body.innerText;
    const cookieHidden = !document.cookie.includes("retailos_session");
    click("Check connection");
    await waitFor(() => ready() && performance.getEntriesByType("resource")
      .filter(e => new URL(e.name).pathname === "/api/ready").length >= 2);
    click("Sign out");
    await waitFor(() => heading("Sign in"));
    fill("username", "DESKTOP-OWNER");
    fill("password", password);
    click("Sign in");
    await waitFor(ready);
    click("Users");
    await waitFor(() => document.querySelector("h2")?.textContent === "User accounts");
    fill("code", "TEST-EAST");
    fill("name", "Synthetic East");
    click("Add store identity");
    await waitFor(() => document.querySelector("[name=store]"));
    fill("username", "desktop-staff");
    fill("password", password);
    document.querySelector("[name=store]").click();
    click("Create user");
    await waitFor(() => document.body.innerText.includes("Account created."));
    click("Sign out");
    await waitFor(() => heading("Sign in"));
    fill("username", "desktop-staff");
    fill("password", password);
    click("Sign in");
    await waitFor(ready);
    const staffLimited = ![...document.querySelectorAll("nav button")].some(item => item.textContent === "Users")
      && document.querySelector(".identity").innerText.includes("Staff");
    click("Sign out");
    await waitFor(() => heading("Sign in"));
    return { text, cookieHidden, staffLimited };
  })()`);
  assert.match(result.text, /SQLite · schema 2/);
  assert.match(result.text, /DuckDB · connected/);
  assert.ok(result.cookieHidden);
  assert.ok(result.staffLimited);
  console.log("SMOKE_READY " + origin);
  window.close();
}).catch(fail);
