const { createInterface } = require("node:readline");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const net = require("node:net");

async function verifyNetworkWindow(window, phase, captureView, downloadTo) {
  const pipe = net.connect(process.env.RETAILOS_SMOKE_PIPE);
  await new Promise((resolve, reject) => { pipe.once("connect", resolve); pipe.once("error", reject); });
  const commands = createInterface({ input: pipe, crlfDelay: Infinity });
  const inputLines = commands[Symbol.asyncIterator]();
  const contents = window.webContents;
  try {
    await contents.executeJavaScript(`(() => {
      const find = name => [...document.querySelectorAll("button")].find(button => button.textContent === name && !button.disabled);
      const click = name => { const button = find(name); if (!button) throw Error("Missing " + name); button.click(); };
      const text = value => document.body.innerText.includes(value);
      const fill = (name, value) => { document.querySelector("[name=" + name + "]").value = value; };
      const chooseFirst = name => {
        const select = document.querySelector("[name=" + name + "]");
        select.value = select.options[1].value;
        select.dispatchEvent(new Event("change", { bubbles: true }));
      };
      const changeNumber = (label, value) => {
        const input = document.querySelector('[aria-label="' + label + '"]');
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, value);
        input.dispatchEvent(new Event("input", { bubbles: true }));
      };
      const wait = async condition => {
        for (let index = 0; index < 200; index++) {
          if (condition()) return;
          const error = document.querySelector("[role=alert]");
          if (error) throw Error(error.textContent);
          await new Promise(resolve => setTimeout(resolve, 50));
        }
        throw Error("Expected network view did not appear");
      };
      window.networkSmoke = {click, text, fill, chooseFirst, changeNumber, wait};
    })()`);
    const run = body => contents.executeJavaScript(`(async () => {
      const {click, text, fill, chooseFirst, changeNumber, wait} = window.networkSmoke;
      ${body}
    })()`);
    const isMaster = phase === "--network-master";
    const enrollOwner = phase !== "--network-store-restart" && phase !== "--network-store-revoked";
    const enrollmentCode = phase === "--network-store" ? (await inputLines.next()).value : undefined;
    if (phase === "--network-store" && !/^[A-Za-z0-9_-]{43}$/.test(enrollmentCode || "")) {
      throw Error("Missing fixture enrollment code");
    }
    await run(`
      await wait(() => document.querySelector('input[name=password]'));
      if (!text(${JSON.stringify(isMaster ? "Master runtime" : "Store runtime")})) throw Error("Missing runtime badge");
      fill("username", ${JSON.stringify(isMaster ? "network-owner" : "store-owner")});
      fill("password", ${JSON.stringify(process.env.RETAILOS_SMOKE_PASSWORD)});
      if (${isMaster && enrollOwner}) fill("setupSecret", ${JSON.stringify("setup-" + process.env.RETAILOS_SMOKE_PASSWORD)});
      if (${Boolean(enrollmentCode)}) {
        fill("enrollmentCode", ${JSON.stringify(enrollmentCode)});
        document.querySelector("[name=trustConfirmed]").checked = true;
      }
      click(${JSON.stringify(enrollOwner ? "Create owner account" : "Sign in")});
      await wait(() => text("Workspace ready"));
    `);
    if (isMaster) {
      const code = await run(`
        click("Network");
        await wait(() => text("Master network"));
        click("Manage store registry");
        await wait(() => text("New store"));
        click("New store");
        await wait(() => document.querySelector('[name=code]'));
        fill("code", "FIXTURE-WEST");
        fill("name", "Fixture West");
        document.querySelector('[name=active]').checked = true;
        click("Save record");
        await wait(() => text("Fixture West"));
        click("Products");
        await wait(() => text("New product"));
        click("New product");
        await wait(() => document.querySelector("[name=sku]"));
        fill("name", "Fixture Tea");
        fill("sku", "TEA-W");
        fill("category", "Beverages");
        fill("cost", "6.00");
        fill("price", "10.00");
        click("Save record");
        await wait(() => text("TEA-W"));
        click("Network");
        await wait(() => document.querySelector('[name=catalogStore]')?.options.length > 1);
        chooseFirst("catalogStore");
        await wait(() => document.querySelector('[name=catalogProduct]')?.options.length > 1);
        chooseFirst("catalogProduct");
        click("Add product to draft");
        await wait(() => document.querySelector('[aria-label="TEA-W opening units"]'));
        changeNumber("TEA-W opening units", "5");
        changeNumber("TEA-W low-stock threshold", "2");
        click("Publish Store catalog");
        await wait(() => text("Published revision 1"));
        await wait(() => document.querySelector('[name=enrollmentStore]')?.options.length > 1);
        const select = document.querySelector('[name=enrollmentStore]');
        select.value = select.options[1].value;
        click("Create enrollment code");
        await wait(() => document.querySelector(".enrollment-code"));
        const code = document.querySelector(".enrollment-code").textContent;
        click("Hide enrollment code");
        await wait(() => !document.querySelector(".enrollment-code"));
        return code;
      `);
      // The parent consumes this fixture code as a private process message and never prints it.
      pipe.write("N1_CODE " + code + "\n");
      if ((await inputLines.next()).value !== "revoke") throw Error("Missing smoke revocation command");
      await run(`
        await wait(() => {
          const store = document.querySelector('[aria-label="View Fixture West"]');
          if (!store || !text("Revoke device") || !text("Redeemed")) return false;
          store.click();
          return true;
        });
        await wait(() => text("Accepted payments") && text("Accepted stock balances") && text("Fixture Tea") && document.querySelector("#network-store-heading"));
      `);
      await captureView(window, "n3-master", [[1366, 768]]);
      await run(`
        document.querySelector("#network-store-heading").scrollIntoView();
      `);
      await captureView(window, "n3-store-detail", [[1366, 768]]);
      await run(`
        click("Open Store analytics");
        await wait(() => text("Publish analytics"));
        click("Publish analytics");
        await wait(() => text("Publication current") && text("Fixture West (FIXTURE-WEST)") && text("Gross profit"));
        click("Delivery");
        await wait(() => text("Unavailable. Stores do not synchronize shipments."));
        click("Acquisition");
        await wait(() => text("Unavailable. Store checkout records guest sales."));
        click("Revenue");
        await wait(() => document.querySelector('[aria-label="Export Period table CSV"]'));
      `);
      const csv = path.join(process.env.RETAILOS_DATA_DIR, "store-report.csv");
      await downloadTo(contents, csv, 'document.querySelector(\'[aria-label="Export Period table CSV"]\').click()');
      assert.match(readFileSync(csv, "utf8"), /"Store","Fixture West \(FIXTURE-WEST\)"/);
      await run(`
        click("Overview");
        await wait(() => text("Executive dashboard") && text("Warehouse up to date") && text("Fixture West"));
      `);
      await captureView(window, "n3-dashboard", [[1920, 1080]]);
      await run(`
        click("AI");
        await wait(() => text("Training covers the synchronized facts") && text("Train models"));
        click("Decision Centre");
        await wait(() => text("Review task policy") && text("Evaluate intelligence now"));
        click("Evaluate intelligence now");
        await wait(() => text("created 0") && text("Human approval"));
        click("WhatsApp");
        await wait(() => text("Automatic delivery disabled") && document.querySelector("[name=sampleStore]")?.options.length > 1);
        chooseFirst("sampleStore");
        click("Run notification simulation");
        await wait(() => text("Simulation recorded. No external delivery.") && text("Simulation sample"));
        click("Network");
        await wait(() => text("Revoke device"));
      `);
      await run(`
        click("Revoke device");
        await wait(() => text("Confirm revoke device"));
        click("Confirm revoke device");
        await wait(() => text("Revoked"));
      `);
      pipe.write("N1_REVOKED\n");
      if ((await inputLines.next()).value !== "stop") throw Error("Missing smoke shutdown command");
    } else if (phase === "--network-store") {
      await run(`
        await wait(() => text("Fixture West") && text("Sync now"));
        click("Sync now");
        await wait(() => text("Catalog and stock ready") && document.querySelector('[aria-label="Orders"]'));
        click("Orders");
        await wait(() => document.querySelector('[aria-label="Add Fixture Tea"]:enabled'));
        document.querySelector('[aria-label="Add Fixture Tea"]').click();
        await wait(() => [...document.querySelectorAll("button:enabled")].some(button => button.textContent === "Review checkout"));
        click("Review checkout");
        await wait(() => document.querySelector("dialog[open] [name=cashTendered]"));
        click("Complete checkout");
        await wait(() => text("Sale posted. Payment recorded.") && text("Print receipt"));
        click("Close receipt");
        click("Overview");
        await wait(() => text("Catalog and stock ready") && text("Sync now"));
        click("Sync now");
        await wait(() => [...document.querySelectorAll(".network-metrics div")].some(item =>
          item.querySelector("dt").textContent === "Acknowledged events" && item.querySelector("dd").textContent === "2"));
      `);
      await captureView(window, "n3-store", [[1366, 768]]);
    } else if (phase === "--network-store-restart") {
      await run(`
        await wait(() => text("Fixture West"));
        click("Check Master connection");
        await wait(() => text("Authenticated connection verified"));
        click("Orders");
        await wait(() => text("Order history"));
        click("Order history");
        await wait(() => document.querySelector('[aria-label^="View order "]'));
      `);
    } else {
      await run(`
        await wait(() => text("Fixture West"));
        click("Check Master connection");
        for (let i = 0; i < 160; i++) {
          if (document.querySelector("[role=alert]")?.textContent.includes("Master rejected")) return;
          await new Promise(resolve => setTimeout(resolve, 50));
        }
        throw Error("Revoked device was not rejected");
      `);
    }
  } finally { commands.close(); pipe.end(); }
}

module.exports = { verifyNetworkWindow };
