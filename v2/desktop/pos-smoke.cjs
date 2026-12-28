const assert = require("node:assert/strict");
const { readFileSync, writeFileSync } = require("node:fs");
const path = require("node:path");

const evidence = () => path.join(process.env.RETAILOS_DATA_DIR, "pos-smoke-sale.json");

async function printableReceipt(window) {
  const contents = window.webContents;
  contents.debugger.attach();
  try {
    await contents.debugger.sendCommand("Emulation.setEmulatedMedia", { media: "print" });
    assert.ok(await contents.executeJavaScript(`
      getComputedStyle(document.querySelector("#root")).display === "none" &&
      getComputedStyle(document.querySelector(".receipt-controls")).display === "none" &&
      getComputedStyle(document.querySelector(".pos-receipt")).display !== "none"
    `), "Print media did not isolate the persisted receipt");
    const pdf = await contents.printToPDF({ printBackground: true });
    assert.equal(pdf.subarray(0, 5).toString(), "%PDF-");
    assert.ok(pdf.length > 1000, "Receipt generated an empty PDF");
    if (process.env.RETAILOS_SMOKE_SCREENSHOTS && !process.env.RETAILOS_SMOKE_CAPTURE_ONLY) {
      writeFileSync(path.join(process.env.RETAILOS_SMOKE_SCREENSHOTS, "pos-printable-receipt.pdf"), pdf);
    }
  } finally {
    await contents.debugger.sendCommand("Emulation.setEmulatedMedia", { media: "" });
    contents.debugger.detach();
  }
}

async function postSyntheticSale(window, run, captureView) {
  await run(`
    const [store, other] = await request("/stores");
    const path = "/stores/" + store.id;
    const dataset = (await request("/synthetic")).dataset;
    const reportPath = "/analytics?start=" + dataset.config.start + "&store=" + store.id;
    const before = (await request(reportPath)).report.summary;
    for (const role of ["staff", "manager", "analyst"]) {
      await request("/users", "POST", {username: "pos-" + role, password: ${JSON.stringify(process.env.RETAILOS_SMOKE_SANDBOX_PASSWORD)},
        role, store_ids: [store.id]});
    }
    await switchAccount("pos-staff");
    navigate("Orders");
    await wait(() => document.querySelector(".workspace-banner select") && document.querySelector(".pos-product"));
    if (document.querySelector(".workspace-banner select").options.length !== 2) throw Error("Unassigned POS stores shown");
    const catalog = await request(path + "/pos/products");
    const [first, second] = catalog.items.filter(item => item.available >= 3);
    if (!first || !second) throw Error("Missing in-stock test products");
    window.posSmoke = {path, other: other.id, reportPath, before, first, second};
  `);
  await captureView(window, "pos-product-selection");
  window.showInactive();
  await run(`
    const {first, second} = window.posSmoke;
    const search = document.querySelector("[name=skuSearch]");
    input(search, first.name);
    await wait(() => document.querySelector('[aria-label="Add ' + first.name + '"]'));
    document.querySelector('[aria-label="Add ' + first.name + '"]').click();
    await wait(() => document.querySelector('[aria-label="Quantity for ' + first.name + '"]'));
    input(search, second.sku);
    search.focus();
  `);
  const contents = window.webContents;
  assert.equal(await contents.executeJavaScript("document.activeElement?.name"), "skuSearch");
  contents.debugger.attach();
  try {
    for (const type of ["keyDown", "keyUp"]) {
      await contents.debugger.sendCommand("Input.dispatchKeyEvent", { type, key: "Enter", code: "Enter", windowsVirtualKeyCode: 13 });
    }
  } finally { contents.debugger.detach(); }
  await run(`
    const {first, second} = window.posSmoke;
    await wait(() => document.querySelector('[aria-label="Quantity for ' + second.name + '"]'));
    input(document.querySelector('[aria-label="Quantity for ' + first.name + '"]'), "2");
    const customer = document.querySelector("[name=posCustomer]");
    if (!customer.options[1]) throw Error("No synthetic customer available");
    choose("posCustomer", customer.options[1].value);
    window.scrollTo(0, 0);
  `);
  await captureView(window, "pos-cart");
  await run(`
    click("Review checkout");
    await wait(() => document.querySelector(".pos-checkout[open]"));
    const expected = window.posSmoke.first.price_minor * 2 + window.posSmoke.second.price_minor;
    window.posSmoke.expected = expected;
    const amount = new Intl.NumberFormat("en-IN", {style:"currency",currency:"INR"}).format(expected / 100);
    if (!document.querySelector(".pos-checkout").innerText.includes(amount)) throw Error("Checkout quote diverged");
    input(document.querySelector("[name=cashTendered]"), ((expected + 500) / 100).toFixed(2));
    await wait(() => text("Change due ₹5.00"));
  `);
  await captureView(window, "pos-checkout");
  await run(`
    const fetcher = window.fetch;
    window.fetch = async (...args) => {
      const response = await fetcher(...args);
      if (String(args[0]).endsWith("/pos/checkout") && response.ok) {
        window.fetch = fetcher;
        throw new Error("Controlled lost checkout response");
      }
      return response;
    };
    click("Complete checkout");
    await wait(() => text("Controlled lost checkout response") && text("Checkout needs confirmation"));
    click("Retry same checkout");
    await wait(() => document.querySelector(".pos-receipt[open]")?.innerText.includes("₹5.00"));
    const {path, first, second, expected} = window.posSmoke;
    const orders = await request(path + "/orders?payment=cash");
    if (orders.length !== 1 || orders[0].total_minor !== expected || !orders[0].customer_name) throw Error("Retry duplicated or altered checkout");
    window.posSmoke.sale = orders[0].id;
    const after = await request(path + "/inventory/workspace?limit=100");
    for (const [product, quantity] of [[first,2],[second,1]]) {
      if (after.balances.find(row => row.product_id === product.id).quantity !== product.available - quantity) {
        throw Error("Checkout did not deduct exactly one sale");
      }
    }
  `);
  await captureView(window, "pos-receipt");
  await printableReceipt(window);
  const sale = await run(`
    click("Close receipt");
    await wait(() => !document.querySelector(".pos-receipt[open]"));
    click("Order history", ".pos-tabs button");
    await wait(() => text("Order details") && text("Order history"));
    if (text("Reverse entire sale")) throw Error("Staff saw a reversal control");
    const {sale, other} = window.posSmoke;
    if ((await fetch("/api/stores/" + other + "/pos/receipts/" + sale)).status !== 403) {
      throw Error("Staff could view another store receipt");
    }
    window.scrollTo(0, document.querySelector(".pos-history").offsetTop - 82);
    return window.posSmoke;
  `);
  await captureView(window, "pos-history");
  writeFileSync(evidence(), JSON.stringify(sale));
  await run(`
    await switchAccount("sandbox-owner");
    await request("/data/warehouse/publish", "POST");
    const {reportPath, before, expected} = window.posSmoke;
    const totals = (await request(reportPath)).report.summary;
    if (totals.orders !== before.orders + 1 || totals.revenue_minor !== before.revenue_minor + expected) {
      throw Error("Published totals do not include exactly one POS sale");
    }
  `);
}

async function reverseSyntheticSale(window, run, captureView) {
  window.showInactive();
  const sale = JSON.parse(readFileSync(evidence(), "utf8"));
  await run(`
    window.posSmoke = ${JSON.stringify(sale)};
    const {path, sale: id, expected, other} = window.posSmoke;
    await switchAccount("pos-analyst");
    navigate("Orders");
    await wait(() => document.querySelector('[aria-label="View order ' + id + '"]'));
    if (document.querySelector(".pos-tabs") || document.querySelector(".pos-products")) throw Error("Analyst saw checkout");
    if ((await request(path + "/pos/receipts/" + id)).total_minor !== expected ||
        (await fetch("/api/stores/" + other + "/orders")).status !== 403) throw Error("Analyst receipt scope was wrong");
    await switchAccount("pos-manager");
    navigate("Orders");
    await wait(() => text("Checkout"));
    click("Order history", ".pos-tabs button");
    await wait(() => document.querySelector('[aria-label="View order ' + id + '"]'));
    document.querySelector('[aria-label="View order ' + id + '"]').click();
    await wait(() => text("Reverse entire sale") && text("Unit cost"));
    click("View receipt");
    await wait(() => document.querySelector(".pos-receipt[open]"));
    const receipt = await request(path + "/pos/receipts/" + id);
    const {first, second} = window.posSmoke;
    if (receipt.cashier !== "pos-staff" || receipt.payment?.method !== "cash" ||
        receipt.payment.amount_minor !== expected || receipt.payment.tendered_minor !== expected + 500 ||
        receipt.payment.change_minor !== 500 || !text("pos-staff") ||
        ![[first, 2], [second, 1]].every(([product, qty]) => receipt.items.some(line =>
          line.product_id === product.id && line.price_minor === product.price_minor && line.quantity === qty))) {
      throw Error("Persisted receipt did not retain the cashier, prices or payment");
    }
    click("Close receipt");
    await wait(() => !document.querySelector(".pos-receipt[open]"));
    const reversal = document.querySelector(".pos-order-details details");
    if (!reversal.open) reversal.querySelector("summary").click();
    await wait(() => reversal.open);
    reversal.querySelector("[name=reversalReason]").value = "Synthetic POS return";
    reversal.querySelector("[name=confirmReversal]").checked = true;
    const form = reversal.querySelector("form");
    if (!form.checkValidity()) throw Error("Reversal form rejected the test confirmation");
    form.requestSubmit();
    await wait(() => {
      const error = document.querySelector(".pos-order-details [role=alert]");
      if (error) throw Error("POS reversal failed: " + error.textContent);
      return text("Order reversed and stock restored.") && text("Synthetic POS return");
    });
    const restored = await request(path + "/inventory/workspace?limit=100");
    for (const product of [window.posSmoke.first, window.posSmoke.second]) {
      if (restored.balances.find(row => row.product_id === product.id).quantity !== product.available) {
        throw Error("Reversal did not restore stock exactly");
      }
    }
    const reversedReceipt = await request(path + "/pos/receipts/" + id);
    if (!reversedReceipt.reversal_id || !reversedReceipt.reversed_at ||
        reversedReceipt.payment.amount_minor !== expected) throw Error("Reversed receipt lost its sale or payment");
    await wait(() => document.querySelector(".pos-order-details form button")?.textContent === "View receipt");
    document.querySelector(".pos-order-details form").requestSubmit();
    await wait(() => {
      const error = document.querySelector(".pos-order-details [role=alert]");
      if (error) throw Error("Could not reopen reversed receipt: " + error.textContent);
      return document.querySelector(".pos-receipt[open]")?.textContent.includes("Order reversed");
    });
  `);
  await captureView(window, "pos-reversal");
  await run(`
    click("Close receipt");
    await wait(() => !document.querySelector(".pos-receipt[open]"));
    await switchAccount("sandbox-owner");
    await request("/data/warehouse/publish", "POST");
    const {reportPath, before} = window.posSmoke;
    const totals = (await request(reportPath)).report.summary;
    if (totals.revenue_minor !== before.revenue_minor || totals.profit_minor !== before.profit_minor ||
        totals.reversed_orders !== before.reversed_orders + 1) throw Error("Reversal did not restore the financial totals");
  `);
}

module.exports = { postSyntheticSale, reverseSyntheticSale };
