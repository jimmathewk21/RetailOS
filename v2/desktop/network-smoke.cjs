const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { createHash, randomBytes } = require("node:crypto");
const { mkdtempSync, readFileSync, rmSync } = require("node:fs");
const net = require("node:net");
const { tmpdir } = require("node:os");
const path = require("node:path");
const { createInterface } = require("node:readline");
const { runElectron } = require("./run.cjs");
const { provisionFixture } = require("./smoke-owner.cjs");

async function freePort() {
  const server = net.createServer();
  await new Promise((resolve, reject) => { server.once("error", reject); server.listen(0, "127.0.0.1", resolve); });
  const port = server.address().port;
  await new Promise(resolve => server.close(resolve));
  return port;
}

async function launch(phase, env) {
  const pipePath = "\\\\.\\pipe\\retailos-n1-" + randomBytes(16).toString("hex");
  const server = net.createServer();
  let code, revoked, connected;
  const inbox = new Promise(resolve => {
    server.once("connection", socket => {
      connected = socket;
      server.close();
      socket.on("error", () => {});
      createInterface({ input: socket }).on("line", line => {
        if (line.startsWith("N1_CODE ")) code = line.slice(8);
        if (line === "N1_REVOKED") revoked = true;
      });
      resolve(socket);
    });
  });
  await new Promise((resolve, reject) => { server.once("error", reject); server.listen(pipePath, resolve); });
  const child = runElectron([path.join(__dirname, "smoke-window.cjs"), phase], {
    env: { ...env, RETAILOS_SMOKE_PIPE: pipePath }, stdio: ["ignore", "pipe", "inherit"], windowsHide: true,
  });
  let localOrigin;
  const lines = createInterface({ input: child.stdout });
  lines.on("line", line => {
    if (line.startsWith("SMOKE_READY http://127.0.0.1:")) localOrigin = line.slice(12);
  });
  const timer = setTimeout(() => child.kill(), 90000);
  const result = new Promise((resolve, reject) => {
    child.once("error", reject);
    child.once("close", resolve);
  }).finally(() => {
    clearTimeout(timer);
    if (server.listening) server.close();
    connected?.destroy();
  });
  async function done() {
    assert.equal(await result, 0, phase + " Electron launch failed");
    assert.match(localOrigin ?? "", /^http:\/\/127\.0\.0\.1:\d+$/);
    await assert.rejects(fetch(localOrigin + "/api/health", { signal: AbortSignal.timeout(2000) }));
  }
  async function wait(test) {
    for (let i = 0; i < 300; i++) {
      const message = test();
      if (message) return message;
      if (child.exitCode !== null) break;
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    throw Error(phase + " did not reach the expected network state");
  }
  async function send(line) {
    const socket = await Promise.race([inbox, result.then(() => { throw Error(phase + " closed the smoke pipe"); })]);
    socket.write(line + "\n");
  }
  return { send, done, result, kill: () => child.kill(),
    issued: () => wait(() => code), revoked: () => wait(() => revoked) };
}

async function verifyNetworkDesktop() {
  const dir = mkdtempSync(path.join(tmpdir(), "retailos-n1-smoke-"));
  const processes = [];
  try {
    const cert = path.join(dir, "fixture.pem");
    const key = path.join(dir, "fixture.key");
    execFileSync("openssl", ["req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", cert,
      "-days", "2", "-subj", "/CN=RetailOS smoke fixture", "-addext", "subjectAltName=IP:127.0.0.1"], { stdio: "ignore" });
    const port = await freePort();
    const password = randomBytes(32).toString("hex");
    provisionFixture(path.join(dir, "master"), "master", password);
    const defaults = { RETAILOS_PORT: "0", RETAILOS_SMOKE_PASSWORD: password };
    const start = async (phase, options) => {
      const instance = await launch(phase, { ...defaults, ...options });
      processes.push(instance);
      return instance;
    };
    const master = await start("--network-master", {
      RETAILOS_MODE: "master", RETAILOS_DATA_DIR: path.join(dir, "master"), RETAILOS_NETWORK_BIND: "127.0.0.1",
      RETAILOS_NETWORK_PORT: String(port), RETAILOS_NETWORK_CERT: cert, RETAILOS_NETWORK_KEY: key,
      RETAILOS_ORGANIZATION_NAME: "RetailOS Network Fixture",
    });
    const code = await master.issued();
    const options = {
      RETAILOS_MODE: "store", RETAILOS_DATA_DIR: path.join(dir, "store"),
      RETAILOS_MASTER_URL: "https://127.0.0.1:" + port, RETAILOS_MASTER_CA: cert,
      RETAILOS_MASTER_CA_SHA256: createHash("sha256").update(readFileSync(cert)).digest("hex"),
    };
    const store = await start("--network-store", options);
    await store.send(code);
    await store.done();
    await (await start("--network-store-restart", options)).done();
    await master.send("revoke");
    await master.revoked();
    await (await start("--network-store-revoked", options)).done();
    await master.send("stop");
    await master.done();
    const socket = net.connect({ host: "127.0.0.1", port });
    try {
      await assert.rejects(new Promise((resolve, reject) => {
        socket.once("connect", resolve);
        socket.once("error", reject);
      }));
    } finally { socket.destroy(); }
    console.log("Network desktop acceptance passed four launches, including TLS enrollment, catalog bootstrap, checkout, scoped reporting and CSV, restart, revocation and listener shutdown.");
  } finally {
    for (const child of processes) child.kill();
    await Promise.allSettled(processes.map(child => child.result));
    assert.equal(path.dirname(dir), path.resolve(tmpdir()));
    rmSync(dir, { recursive: true, force: true, maxRetries: 5, retryDelay: 250 });
  }
}

module.exports = { verifyNetworkDesktop };
