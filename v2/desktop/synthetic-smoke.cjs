const { postSyntheticSale, reverseSyntheticSale } = require("./pos-smoke.cjs");

async function verifySynthetic(window, phase, captureView) {
  const contents = window.webContents;
  await contents.executeJavaScript(`(() => {
    const text = value => document.body.innerText.includes(value);
    const button = (name, selector = "button") => [...document.querySelectorAll(selector)]
      .find(node => node.textContent === name);
    const click = (name, selector) => {
      const node = button(name, selector);
      if (!node) throw Error("Missing control " + name);
      node.click();
    };
    const wait = async condition => {
      for (let i = 0; i < 800; i++) {
        if (condition()) return;
        await new Promise(resolve => setTimeout(resolve, 50));
      }
      throw Error("Synthetic desktop screen timed out: " + document.body.innerText.slice(-480));
    };
    const request = async (path, method = "GET", data) => {
      const response = await fetch("/api" + path, { method, ...(data ? {
        headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
      } : {}) });
      if (!response.ok) throw Error(path + " returned " + response.status);
      return response.json();
    };
    const fill = (name, value) => { document.querySelector("[name=" + name + "]").value = value; };
    const input = (target, value) => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(target, value);
      target.dispatchEvent(new Event("input", { bubbles: true }));
    };
    const choose = (name, value) => {
      const input = document.querySelector("[name=" + name + "]");
      input.value = value;
      input.dispatchEvent(new Event("change", { bubbles: true }));
    };
    const navigate = name => click(name, "aside nav button");
    const authenticate = async (sandbox, enroll = false, username) => {
      await wait(() => document.querySelector("[name=password]"));
      if (text("Synthetic sandbox") !== sandbox) throw Error("Incorrect workspace identity at sign-in");
      fill("username", username ?? (sandbox ? "sandbox-owner" : "desktop-primary"));
      fill("password", sandbox ? ${JSON.stringify(process.env.RETAILOS_SMOKE_SANDBOX_PASSWORD)}
        : ${JSON.stringify(process.env.RETAILOS_SMOKE_PASSWORD)});
      if (enroll) fill("setupSecret", ${JSON.stringify("setup-" + process.env.RETAILOS_SMOKE_PASSWORD)});
      click(enroll ? "Create owner account" : "Sign in");
      await wait(() => text("Workspace ready") && document.querySelector(".app-header"));
      if (document.querySelector(".app-header").innerText.includes("Synthetic sandbox") !== sandbox) {
        throw Error("Persistent workspace badge is incorrect");
      }
    };
    const switchAccount = async username => {
      click("Sign out");
      await authenticate(true, false, username);
    };
    window.syntheticSmoke = { text, click, wait, request, fill, choose, navigate, authenticate, switchAccount, input };
  })()`);
  const run = body => contents.executeJavaScript(`(async () => {
    const {text, click, wait, request, fill, choose, navigate, authenticate, switchAccount, input} = window.syntheticSmoke;
    ${body}
  })()`);

  if (phase === "--synthetic-prepare") {
    await run(`
      await authenticate(false, true);
      click("Load demonstration data");
      await wait(() => text("Demonstration data added."));
      navigate("Data Hub");
      await wait(() => document.querySelector("[name=simulationPreset]"));
      choose("simulationPreset", "business");
      await wait(() => document.querySelector("[name=stores]")?.value === "3");
      click("Preview volume");
      await wait(() => text("Estimated volume") && text("7,200 baseline"));
      window.scrollTo(0, 0);
    `);
    await captureView(window, "synthetic-configuration");
    await run(`
      fill("sandboxUsername", "sandbox-owner");
      fill("sandboxPassword", ${JSON.stringify(process.env.RETAILOS_SMOKE_SANDBOX_PASSWORD)});
      fill("confirmation", "GENERATE");
      click("Start generation");
      await wait(() => /[1-9][0-9]* simulated days committed/.test(document.body.innerText));
      await wait(() => text("Generation complete.") && text("Initial publication"));
      const result = await request("/synthetic");
      if (result.dataset.config.stores !== 3 || result.dataset.summary.orders < 5000 ||
          !result.dataset.summary.reconciled || result.dataset.publication.pending ||
          (await request("/stores")).length !== 1) throw Error("Synthetic workspace was not published in isolation");
      window.scrollTo(0, document.querySelector(".synthetic-preview").offsetTop - 85);
    `);
    await captureView(window, "synthetic-result");
    await run(`
      click("Open synthetic sandbox on restart");
      await wait(() => text("Close and reopen RetailOS to open the synthetic sandbox."));
    `);
  } else if (phase === "--synthetic-open") {
    await run(`
      await authenticate(true);
      await wait(() => document.querySelector(".dashboard-trend"));
      if (!text("Generated history (UTC)") || text("Decision Centre")) throw Error("Incorrect sandbox dashboard");
    `);
    await captureView(window, "synthetic-dashboard");
    await run(`
      navigate("Inventory");
      await wait(() => text("75 balances") && document.querySelector(".inventory-balances table"));
      document.querySelector(".inventory-balances td button").click();
      await wait(() => text("Ledger total matches") && document.querySelector("dialog[open] table"));
    `);
    await captureView(window, "synthetic-inventory");
    await run(`
      click("Close details");
      await wait(() => !document.querySelector("dialog[open]"));
      navigate("Analytics");
      await wait(() => text("Executive overview") && text("Reported dates"));
      for (const [name, marker] of [
        ["Revenue", "Monthly net revenue"], ["Cities & stores", "City and store performance"],
        ["Products", "Ranked by net units"], ["Inventory", "Historical turnover"],
        ["Delivery", "Shipment status at period end"], ["Seasonal demand", "Ranked product demand by month"],
        ["Acquisition", "New and returning buyers by month"], ["Customer value", "Historical realized customer value"],
        ["Market baskets", "Market basket insights"],
      ]) {
        click(name, ".report-navigation button");
        await wait(() => text(marker));
      }
      window.scrollTo(0, document.querySelector(".bi-panel").offsetTop - 85);
    `);
    await captureView(window, "synthetic-analytics");
    await run(`
      navigate("AI");
      await wait(() => text("Current warehouse publication") && text("Train models"));
      click("Train models");
      await wait(() => text("Model version") && text("Stockout risk rankings"));
      const result = await request("/predictive");
      if (!result.model || result.pending || result.series.length < 1 || result.stores.length !== 3) {
        throw Error("Predictive workspace did not train on the synthetic publication");
      }
    `);
    await postSyntheticSale(window, run, captureView);
  } else if (phase === "--synthetic-restart") {
    await run(`
      await authenticate(true);
      await wait(() => document.querySelector(".dashboard-trend"));
      const result = await request("/synthetic");
      const model = await request("/predictive");
      if (result.dataset.summary.orders < 5000 || !model.model) throw Error("Sandbox did not persist");
    `);
    await reverseSyntheticSale(window, run, captureView);
    await run(`
      navigate("Data Hub");
      await wait(() => text("Open primary workspace on restart"));
      click("Open primary workspace on restart");
      await wait(() => text("Close and reopen RetailOS to open the primary workspace."));
    `);
  } else if (phase === "--synthetic-return") {
    await run(`
      await authenticate(false);
      const shops = await request("/stores");
      if (shops.length !== 1 || shops[0].name !== "Demo Market" || (await request("/products")).length !== 3) {
        throw Error("Primary workspace data changed during sandbox use");
      }
      const stock = await request("/stores/" + shops[0].id + "/inventory/workspace");
      if (stock.summary.units !== 30 || stock.summary.balances !== 3 ||
          (await request("/users")).length !== 1 || (await request("/stores/" + shops[0].id + "/orders")).length) {
        throw Error("Primary data or accounts changed during sandbox use");
      }
    `);
  } else {
    throw Error("Unknown sandbox smoke phase");
  }
}

module.exports = { verifySynthetic };
