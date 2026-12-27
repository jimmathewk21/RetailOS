const { createInterface } = require("node:readline");
const net = require("node:net");

async function verifyNetworkWindow(window, phase, captureView) {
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
      const wait = async condition => {
        for (let index = 0; index < 200; index++) {
          if (condition()) return;
          const error = document.querySelector("[role=alert]");
          if (error) throw Error(error.textContent);
          await new Promise(resolve => setTimeout(resolve, 50));
        }
        throw Error("Expected network view did not appear");
      };
      window.networkSmoke = {click, text, fill, wait};
    })()`);
    const run = body => contents.executeJavaScript(`(async () => {
      const {click, text, fill, wait} = window.networkSmoke;
      ${body}
    })()`);
    const isMaster = phase === "--network-master";
    const enrollOwner = phase !== "--network-store-restart" && phase !== "--network-store-revoked";
    await run(`
      await wait(() => document.querySelector('input[name=password]'));
      if (!text(${JSON.stringify(isMaster ? "Master runtime" : "Store runtime")})) throw Error("Missing runtime badge");
      fill("username", ${JSON.stringify(isMaster ? "network-owner" : "store-owner")});
      fill("password", ${JSON.stringify(process.env.RETAILOS_SMOKE_PASSWORD)});
      click(${JSON.stringify(enrollOwner ? "Create owner account" : "Sign in")});
      await wait(() => text("Workspace ready"));
    `);
    if (isMaster) {
      const code = await run(`
        click("Manage store registry");
        await wait(() => text("New store"));
        click("New store");
        await wait(() => document.querySelector('[name=code]'));
        fill("code", "FIXTURE-WEST");
        fill("name", "Fixture West");
        document.querySelector('[name=active]').checked = true;
        click("Save record");
        await wait(() => text("Fixture West"));
        click("Network");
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
        click("Reload network status");
        await wait(() => text("Enrolled") && text("Revoke device") && text("Redeemed"));
      `);
      await captureView(window, "n1-master");
      await run(`
        click("Revoke device");
        await wait(() => text("Confirm revoke device"));
        click("Confirm revoke device");
        await wait(() => text("Revoked"));
      `);
      await captureView(window, "n1-master-revoked");
      pipe.write("N1_REVOKED\n");
      if ((await inputLines.next()).value !== "stop") throw Error("Missing smoke shutdown command");
    } else if (phase === "--network-store") {
      const { value: code } = await inputLines.next();
      if (!/^[A-Za-z0-9_-]{43}$/.test(code || "")) throw Error("Missing fixture enrollment code");
      await run(`
        await wait(() => document.querySelector("[name=deviceEnrollmentCode]"));
        fill("deviceEnrollmentCode", ${JSON.stringify(code)});
        document.querySelector(".operations-workspace input[type=checkbox]").checked = true;
        click("Enroll Store device");
        await wait(() => text("Authenticated connection verified") && text("Fixture West") && text("Catalog and stock setup pending"));
      `);
      await captureView(window, "n1-store");
    } else if (phase === "--network-store-restart") {
      await run(`
        await wait(() => text("Fixture West"));
        click("Check Master connection");
        await wait(() => text("Authenticated connection verified"));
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
      await captureView(window, "n1-store-revoked");
    }
  } finally { commands.close(); pipe.end(); }
}

module.exports = { verifyNetworkWindow };
