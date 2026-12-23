const { app } = require("electron");
const { mkdirSync, readFileSync, writeFileSync } = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const { launch } = require("./workspace.cjs");

app.setPath("userData", path.join(process.env.RETAILOS_DATA_DIR, "profile"));
function fail(err) {
  console.error(err);
  app.once("will-quit", () => app.exit(1));
  app.quit();
}

async function captureView(window, name) {
  const output = process.env.RETAILOS_SMOKE_SCREENSHOTS;
  if (!output) return;
  const contents = window.webContents;
  window.showInactive();
  mkdirSync(output, { recursive: true });
  contents.debugger.attach();
  try {
    if (name === "dashboard") {
      await contents.executeJavaScript('document.querySelector(".sidebar-toggle").focus()');
      await contents.debugger.sendCommand("Input.dispatchKeyEvent", { type: "keyDown", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9 });
      await contents.debugger.sendCommand("Input.dispatchKeyEvent", { type: "keyUp", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9 });
      assert.equal(await contents.executeJavaScript("document.activeElement.textContent"), "Sign out");
      await contents.executeJavaScript("document.activeElement.blur()");
    }
    for (const [width, height] of [[1024, 768], [1366, 768], [1920, 1080]]) {
      await contents.debugger.sendCommand("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false });
      const layout = await contents.executeJavaScript("({ width: innerWidth, document: document.documentElement.scrollWidth })");
      assert.equal(layout.width, width);
      assert.ok(layout.document <= width, `${name} overflows at ${width}px`);
      const shot = await contents.debugger.sendCommand("Page.captureScreenshot", { format: "png" });
      writeFileSync(path.join(output, `${name}-${width}x${height}.png`), Buffer.from(shot.data, "base64"));
    }
  } finally {
    await contents.debugger.sendCommand("Emulation.clearDeviceMetricsOverride");
    contents.debugger.detach();
    window.hide();
  }
}

launch({ show: false, onFailure: fail }).then(async ({ window, origin }) => {
  const contents = window.webContents;
  contents.backgroundThrottling = false;
  window.setSize(1024, 720);
  const restart = process.argv.includes("--retail-restart");
  const restored = process.argv.includes("--restore-restart");
  if (restart) {
    for (let i = 0; i < 100 && !(await contents.executeJavaScript('Boolean(document.querySelector("input[name=password]"))')); i++) {
      await new Promise(resolve => setTimeout(resolve, 50));
    }
    await captureView(window, "sign-in");
  }
  const result = await contents.executeJavaScript(`(async () => {
    async function waitFor(test) {
      for (let i = 0; i < 200; i++) {
        if (test()) return;
        await new Promise(resolve => setTimeout(resolve, 50));
      }
      throw Error("Expected desktop screen did not render: " + document.body.innerText.slice(-650));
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
    function chooseOption(input, pattern) {
      const option = [...input.options].find(item => item.textContent.includes(pattern));
      if (!option) throw Error("Missing option: " + pattern);
      input.value = option.value;
      input.dispatchEvent(new Event("change", { bubbles: true }));
    }
    function chooseProduct(name, pattern) {
      chooseOption(document.querySelector("[name=" + name + "]"), pattern);
    }
    function balance(product, expected) {
      return [...document.querySelectorAll("tr")].some(row =>
        row.cells[1]?.textContent === product && row.cells[2]?.textContent === String(expected));
    }
    const teaBalance = expected => balance("Demo Assam Tea", expected);
    const pageText = text => document.body.innerText.includes(text);
    const heading = text => document.querySelector("h1")?.textContent === text;
    const ready = () => document.querySelector(".workspace-status h2")?.textContent === "Workspace ready";
    const password = ${JSON.stringify(process.env.RETAILOS_SMOKE_PASSWORD)};
    async function signIn(username) {
      await waitFor(() => heading("Sign in"));
      fill("username", username);
      fill("password", password);
      click("Sign in");
      await waitFor(ready);
    }
    async function request(path, method = "GET", data) {
      const response = await fetch("/api" + path, {
        method,
        ...(data ? { headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) } : {}),
      });
      if (!response.ok) throw Error(path + " returned " + response.status);
      return response.json();
    }
    if (${restored}) {
      await signIn("desktop-owner");
      const stores = await request("/stores");
      if (stores.some(store => store.code === "AFTER-BACKUP")) throw Error("Post-backup write survived restore");
      click("Backups");
      await waitFor(() => pageText("Restore a workspace") && !pageText("Restore scheduled."));
      click("Data Hub");
      await waitFor(() => pageText("Up to date") && pageText("synthetic-customers.csv"));
      click("Inventory");
      await waitFor(() => document.querySelector(".content > label select"));
      chooseOption(document.querySelector(".content > label select"), "Demo Market");
      await waitFor(() => teaBalance(12) && balance("Demo Bar Soap", 7));
      click("Decision Centre");
      await waitFor(() => [...document.querySelectorAll("button")].some(item => item.textContent === "Purchase orders"));
      click("Purchase orders");
      await waitFor(() => document.querySelector('[aria-label^="View purchase "]'));
      document.querySelector('[aria-label^="View purchase "]').click();
      await waitFor(() => pageText("Synthetic goods delivered") && pageText("Balance"));
      return { restored: true };
    }
    if (${restart}) {
      await signIn("desktop-owner");
      click("Data Hub");
      await waitFor(() => pageText("synthetic-customers.csv") && pageText("Up to date"));
      click("Inventory");
      await waitFor(() => teaBalance(12) && pageText("SMOKE-RECEIPT"));
      click("Orders");
      await waitFor(() => document.querySelector('[aria-label^="View order "]'));
      document.querySelector('[aria-label^="View order "]').click();
      await waitFor(() => pageText("Order details") && pageText("₹257.50") &&
        pageText("Demo Assam Tea") && pageText("Demo Bar Soap"));
      click("Analytics");
      await waitFor(() => pageText("Executive overview"));
      click("Load analytics demo");
      await waitFor(() => pageText("Warehouse updates are pending") && pageText("Synthetic analytics data loaded"));
      click("Publish analytics");
      await waitFor(() => pageText("Warehouse published.") && pageText("₹32.30"));
      await waitFor(() => [...document.querySelectorAll(".bi-track span")].some(bar =>
        Number.parseFloat(getComputedStyle(bar).width) > 5));
      chooseProduct("city", "Pune");
      click("Apply filters");
      await waitFor(() => pageText("₹19.90") && !pageText("₹32.30"));
      click("Market baskets");
      await waitFor(() => pageText("eligible orders") && pageText("BI Demo Soap"));
      click("Reload analytics");
      await waitFor(() => pageText("Last successful publication") && pageText("eligible orders"));
      click("AI");
      await waitFor(() => pageText("No trained model is available"));
      click("Load predictive demo");
      await waitFor(() => pageText("Predictive demo loaded"));
      click("Publish predictive source");
      await waitFor(() => pageText("Warehouse publication checked.") && !pageText("Publish pending warehouse changes"));
      click("Train models");
      await waitFor(() => pageText("Model version") && pageText("Stockout risk rankings") && pageText("ML Demo Coast"));
      chooseProduct("prediction-store", "ML Demo Coast");
      await waitFor(() => pageText("ML Demo Tea at ML Demo Coast") && pageText("Forecast daily demand (units)") &&
        [...document.querySelectorAll(".bi-track span")].some(bar => Number.parseFloat(getComputedStyle(bar).width) > 5));
      await waitFor(() => pageText("Synthetic demonstration series") && pageText("Chronological holdout comparison") &&
        pageText("Suggested units") && pageText("Revenue anomaly observations"));
      click("Reload predictions");
      await waitFor(() => pageText("ML Demo Tea at ML Demo Coast") && pageText("Model version"));
      click("Decision Centre");
      await waitFor(() => [...document.querySelectorAll("button")].some(item => item.textContent === "Automation"));
      click("Automation");
      await waitFor(() => document.querySelector("[name=maximum]"));
      fill("maximum", "2");
      click("Save policy");
      await waitFor(() => pageText("Decision policy saved."));
      click("Suppliers");
      await waitFor(() => document.querySelector("[name=code]"));
      fill("code", "SMOKE-SUPPLIER");
      fill("name", "Synthetic Supplier");
      click("Create supplier");
      await waitFor(() => pageText("Supplier saved."));
      click("Proposals");
      await waitFor(() => document.querySelector("[name=recommendation]"));
      chooseProduct("recommendation", "ML Demo Hill");
      chooseProduct("supplier", "Synthetic Supplier");
      fill("justification", "Synthetic replenishment review");
      click("Create proposal");
      await waitFor(() => pageText("Decision details") && pageText("Current validation passed."));
      fill("reason", "Checked demand and inventory");
      click("Approve proposal");
      await waitFor(() => document.querySelector("[name=execute-confirm]"));
      document.querySelector("[name=execute-confirm]").click();
      click("Execute approved decision");
      await waitFor(() => pageText("Execution receipt") && pageText("Inventory change 0 units"));
      click("Purchase orders");
      await waitFor(() => document.querySelector('[aria-label^="View purchase "]'));
      document.querySelector('[aria-label^="View purchase "]').click();
      await waitFor(() => document.querySelector("[name=receive-confirm]"));
      fill("reference", "Synthetic goods delivered");
      document.querySelector("[name=receive-confirm]").click();
      click("Receive purchased goods");
      await waitFor(() => pageText("Goods receipt recorded.") && pageText("Synthetic goods delivered") && pageText("Balance"));
      click("AI");
      await waitFor(() => pageText("The active model is stale."));
      click("Publish predictive source");
      await waitFor(() => pageText("Warehouse publication checked."));
      click("Train models");
      await waitFor(() => pageText("Training queued.") && pageText("Model version") && !pageText("The active model is stale."));
      click("Decision Centre");
      await waitFor(() => document.querySelector("[name=recommendation]"));
      chooseProduct("recommendation", "ML Demo Hill");
      chooseProduct("proposal-kind", "Immediate internal transfer");
      await waitFor(() => document.querySelector("[name=source-store]"));
      chooseProduct("source-store", "ML Demo Coast");
      fill("justification", "Demonstration stock redistribution");
      click("Create proposal");
      await waitFor(() => pageText("Decision details") && pageText("Current validation passed."));
      fill("reason", "Checked both source and destination");
      click("Approve proposal");
      await waitFor(() => document.querySelector("[name=execute-confirm]"));
      document.querySelector("[name=execute-confirm]").click();
      click("Execute approved decision");
      await waitFor(() => pageText("Execution receipt") && pageText("Publication event") &&
        [...document.querySelectorAll("td")].some(cell => cell.textContent === "-2"));
      click("Data Hub");
      await waitFor(() => pageText("Updates pending"));
      click("Synchronize warehouse");
      await waitFor(() => pageText("Warehouse synchronized.") && pageText("Up to date"));
      click("Backups");
      await waitFor(() => document.querySelector("a[download]"));
      return { persisted: true };
    }
    await waitFor(() => heading("Create the owner account"));
    fill("username", "desktop-owner");
    fill("password", password);
    click("Create owner account");
    await waitFor(ready);
    await waitFor(() => pageText("Awaiting first publication"));
    if (document.querySelector(".dashboard-metrics")) throw Error("Unpublished dashboard displayed metrics");
    const text = document.body.innerText;
    const cookieHidden = !document.cookie.includes("retailos_session");
    click("Check connection");
    await waitFor(() => ready() && performance.getEntriesByType("resource")
      .filter(e => new URL(e.name).pathname === "/api/ready").length >= 2);
    click("Data Hub");
    await waitFor(() => document.querySelector("[name=file]"));
    chooseProduct("dataset", "Customers");
    const transfer = new DataTransfer();
    transfer.items.add(new File(["customer_ref,name\\nsmoke-1,Synthetic Customer\\nsmoke-2,\\nsmoke-1,Synthetic Customer\\n"],
      "synthetic-customers.csv", { type: "text/csv" }));
    const upload = document.querySelector("[name=file]");
    upload.files = transfer.files;
    upload.dispatchEvent(new Event("change", { bubbles: true }));
    click("Preview file");
    await waitFor(() => pageText("1 valid") && pageText("1 rejected") && pageText("1 duplicates") &&
      pageText("Operational records are unchanged"));
    click("Confirm import");
    await waitFor(() => pageText("Import complete. 1 accepted, 1 rejected"));
    click("Overview");
    await waitFor(ready);
    click("Load demonstration data");
    await waitFor(() => pageText("Demonstration data added."));
    click("Inventory");
    await waitFor(() => teaBalance(10) && document.querySelector('[name=product] option[value]:not([value=""])'));
    chooseProduct("product", "Demo Assam Tea");
    fill("quantity", "4");
    fill("reason", "Synthetic receipt");
    fill("reference", "SMOKE-RECEIPT");
    click("Record stock movement");
    await waitFor(() => teaBalance(14) && pageText("SMOKE-RECEIPT"));
    click("Orders");
    await waitFor(() => [...document.querySelectorAll("button")].some(node => node.textContent === "Create order"));
    click("Create order");
    await waitFor(() => document.querySelector('[name=line-product-0] option[value]:not([value=""])'));
    chooseProduct("line-product-0", "Demo Assam Tea");
    const quantity = document.querySelector('[name=line-quantity-0]');
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(quantity, "2");
    quantity.dispatchEvent(new Event("input", { bubbles: true }));
    click("Add item");
    await waitFor(() => document.querySelector('[name=line-product-1] option[value]:not([value=""])'));
    chooseProduct("line-product-1", "Demo Bar Soap");
    await waitFor(() => pageText("Estimated total ₹257.50"));
    click("Post order");
    await waitFor(() => pageText("Order posted.") && pageText("Order details") && pageText("₹257.50"));
    click("Inventory");
    await waitFor(() => teaBalance(12) && balance("Demo Bar Soap", 7));
    click("Data Hub");
    await waitFor(() => pageText("Updates pending"));
    click("Synchronize warehouse");
    await waitFor(() => pageText("Up to date") && pageText("Warehouse synchronized."));
    click("Sign out");
    await signIn("DESKTOP-OWNER");
    const [assigned] = await request("/stores");
    const other = await request("/stores", "POST", { code: "OTHER-SMOKE", name: "Other smoke store" });
    for (const role of ["manager", "analyst"]) {
      await request("/users", "POST", { username: "desktop-" + role, password, role, store_ids: [assigned.id] });
    }
    click("Users");
    await waitFor(() => document.querySelector("h2")?.textContent === "User accounts");
    await waitFor(() => document.querySelector("[name=store]"));
    fill("username", "desktop-staff");
    fill("password", password);
    document.querySelector("[name=store][value='" + assigned.id + "']").click();
    click("Create user");
    await waitFor(() => document.body.innerText.includes("Account created."));
    await request("/data/warehouse/publish", "POST");
    click("Sign out");
    await signIn("desktop-staff");
    const staffLimited = ![...document.querySelectorAll("nav button")].some(item =>
      ["Users", "Data Hub", "Analytics", "AI", "Decision Centre", "Backups"].includes(item.textContent))
      && document.querySelector(".header-account").innerText.includes("Staff");
    for (const role of ["staff", "manager", "analyst"]) {
      if (role !== "staff") await signIn("desktop-" + role);
      const stores = await request("/stores");
      if (stores.length !== 1 || stores[0].id !== assigned.id ||
          (await fetch("/api/stores/" + other.id + "/inventory")).status !== 403 ||
          (await fetch("/api/workspace/backup")).status !== 403) {
        throw Error("Store or backup scope failed for " + role);
      }
      if (role === "staff") {
        if (!heading("Retail workspace") || document.querySelector(".dashboard-metrics")) throw Error("Staff analytics shown");
      } else {
        await waitFor(() => document.querySelector(".dashboard-metrics") && pageText("₹257.50"));
        const choices = document.querySelector(".dashboard-toolbar label:nth-child(2) select");
        if (!choices || choices.options.length !== 2 || !choices.options[1].textContent.includes("Demo Market")) {
          throw Error("Dashboard store choices were not scoped for " + role);
        }
      }
      click("Sign out");
      await waitFor(() => heading("Sign in"));
    }
    return { text, cookieHidden, staffLimited };
  })()`);
  if (restored) {
    assert.ok(result.restored);
  } else if (restart) {
    assert.ok(result.persisted);
    await contents.executeJavaScript(`(async () => {
      const click = name => [...document.querySelectorAll("nav button, .content button")].find(button => button.textContent === name).click();
      const wait = async selector => {
        for (let i = 0; i < 150; i++) {
          const result = document.querySelector(selector);
          if (result) return result;
          await new Promise(resolve => setTimeout(resolve, 50));
        }
        throw Error("Missing dashboard check: " + selector);
      };
      const fetcher = window.fetch;
      window.fetch = async (...args) => String(args[0]).startsWith("/api/analytics?")
        ? new Response(JSON.stringify({ error: { message: "Controlled analytics failure" } }), { status: 503 })
        : fetcher(...args);
      click("Overview");
      if (document.querySelector(".dashboard-metrics")) throw Error("Loading dashboard displayed old metrics");
      const error = await wait(".dashboard [role=alert]");
      if (error.textContent !== "Controlled analytics failure") throw Error("Dashboard hid the API error");
      window.fetch = fetcher;
      click("Try again");
      await wait(".dashboard-trend");
      const toggle = document.querySelector(".sidebar-toggle");
      toggle.focus();
      if (document.activeElement !== toggle) throw Error("Sidebar toggle cannot receive keyboard focus");
      toggle.click();
      await wait(".shell-collapsed");
      if (getComputedStyle(document.querySelector("aside")).position !== "sticky") throw Error("Sidebar is not sticky");
      toggle.click();
      await new Promise(resolve => setTimeout(resolve, 25));
    })()`);
    await captureView(window, "dashboard");
    await contents.executeJavaScript(`(async () => {
      document.querySelector('nav button[aria-label="AI"]').click();
      for (let i = 0; i < 120; i++) {
        if (document.body.innerText.includes("Forecast daily demand")) {
          window.scrollTo(0, document.querySelector(".content article:last-child").offsetTop);
          await new Promise(resolve => setTimeout(resolve, 25));
          if (scrollY < 100 || document.querySelector(".app-header").getBoundingClientRect().top !== 0 ||
            document.querySelector("aside").getBoundingClientRect().top < 0) throw Error("Shell did not stay available while scrolling");
          return;
        }
        await new Promise(resolve => setTimeout(resolve, 50));
      }
      throw Error("Long predictive workspace did not load");
    })()`);
    await captureView(window, "long-workspace");
    await contents.executeJavaScript('document.querySelector(\'nav button[aria-label="Backups"]\').click()');
    for (let i = 0; i < 100 && !(await contents.executeJavaScript('Boolean(document.querySelector("a[download]"))')); i++) {
      await new Promise(resolve => setTimeout(resolve, 50));
    }
    const backup = path.join(process.env.RETAILOS_DATA_DIR, "acceptance.zip");
    const downloaded = new Promise((resolve, reject) => {
      contents.session.once("will-download", (_event, item) => {
        item.setSavePath(backup);
        item.once("done", (_event, state) => {
          if (state === "completed") resolve();
          else reject(new Error("Workspace backup download " + state));
        });
      });
    });
    await contents.executeJavaScript('document.querySelector("a[download]").click(); true;', true);
    await downloaded;
    const archive = readFileSync(backup).toString("base64");
    await contents.executeJavaScript(`(async () => {
      const sale = await fetch("/api/stores", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: "AFTER-BACKUP", name: "Store written after backup" }),
      });
      if (!sale.ok) throw Error("Could not create the post-backup store");
      const bytes = Uint8Array.from(atob(${JSON.stringify(archive)}), character => character.charCodeAt(0));
      const transfer = new DataTransfer();
      transfer.items.add(new File([bytes], "acceptance.zip", { type: "application/zip" }));
      document.querySelector("[name=archive]").files = transfer.files;
      document.querySelector("[name=confirmation]").value = "RESTORE";
      [...document.querySelectorAll("button")].find(item => item.textContent === "Validate and schedule restore").click();
      for (let i = 0; i < 200; i++) {
        if (document.body.innerText.includes("Restore scheduled.")) return;
        await new Promise(resolve => setTimeout(resolve, 50));
      }
      throw Error("Restore did not schedule: " + document.body.innerText.slice(-300));
    })()`);
  } else {
    assert.match(result.text, /SQLite · schema 8/);
    assert.match(result.text, /DuckDB · connected/);
    assert.ok(result.cookieHidden);
    assert.ok(result.staffLimited);
  }
  console.log("SMOKE_READY " + origin);
  window.close();
}).catch(fail);
