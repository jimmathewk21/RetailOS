const { app, BrowserWindow, session } = require("electron");
const { appendFileSync, existsSync, statSync, renameSync } = require("node:fs");
const { spawn } = require("node:child_process");
const { randomBytes } = require("node:crypto");
const { createInterface } = require("node:readline");
const path = require("node:path");

const root = app.isPackaged ? path.join(process.resourcesPath, "runtime") : path.resolve(__dirname, "..");
let backend;
let finished;
let quitting = false;

function record(event, fields = {}) {
  if (!app.isPackaged) return;
  const log = path.join(app.getPath("userData"), "desktop.log");
  try {
    if (existsSync(log) && statSync(log).size > 1024 * 1024) renameSync(log, log + ".previous");
    appendFileSync(log, JSON.stringify({ time: new Date().toISOString(), event, ...fields }) + "\n");
  } catch {
    // A read-only profile is reported by the normal startup checks.
  }
}

function startBackend(onFailure, desktopKey) {
  const python = app.isPackaged ? path.join("python", "python.exe") :
    path.join(".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
  const env = { ...process.env, RETAILOS_DESKTOP_KEY: desktopKey };
  if (app.isPackaged) {
    env.RETAILOS_PORT = "0";
    env.RETAILOS_DIAGNOSTICS = "1";
  }
  const args = ["-B", "-m", "backend", "--managed"];
  if (process.argv.includes("--live-workspace")) args.push("--live-workspace");
  backend = spawn(path.join(root, python), args, {
    cwd: root, windowsHide: true, stdio: ["pipe", "pipe", "inherit"],
    env,
  });
  backend.stdin.on("error", () => {}); // A failed startup may already have closed its pipe.
  finished = new Promise(resolve => backend.once("close", code => {
    record("backend.closed", { code });
    resolve();
  }));
  const lines = createInterface({ input: backend.stdout });
  return new Promise((resolve, reject) => {
    let listening = false;
    const timer = setTimeout(() => reject(new Error("Backend startup timed out. Check the RetailOS data directory for logs.")), 30000);
    backend.once("error", err => { clearTimeout(timer); reject(err); });
    backend.once("close", code => {
      clearTimeout(timer);
      const error = new Error(`Local backend stopped (exit ${code}). Check the data directory and backend logs.`);
      if (!listening) reject(error);
      else if (!quitting) onFailure(error);
    });
    lines.on("line", line => {
      try {
        const { event, port } = JSON.parse(line);
        if (event !== "listening" || !Number.isInteger(port) || port < 1 || port > 65535) return;
        listening = true;
        record("backend.listening", { port });
        clearTimeout(timer);
        resolve(`http://127.0.0.1:${port}`);
      } catch {
        reject(new Error("Backend returned an invalid startup message."));
      }
    });
  });
}

async function launch({ show = true, onFailure }) {
  record("desktop.starting");
  app.on("window-all-closed", () => app.quit());
  app.on("before-quit", event => {
    if (!backend || quitting) return;
    event.preventDefault();
    quitting = true;
    backend.stdin.end();
    const deadline = setTimeout(() => backend.kill(), 8000);
    finished.finally(() => {
      clearTimeout(deadline);
      backend = undefined;
      app.quit();
    });
  });
  await app.whenReady();
  if (!existsSync(path.join(root, "ui", "dist", "index.html"))) {
    throw new Error(app.isPackaged ? "The installed frontend is missing. Reinstall RetailOS." :
      "Build the workspace first with npm run build.");
  }
  const desktopKey = randomBytes(32).toString("hex");
  const origin = await startBackend(onFailure, desktopKey);
  if (quitting) throw new Error("Startup cancelled.");
  const workspaceSession = session.fromPartition("retailos-workspace");
  await workspaceSession.setProxy({ mode: "direct" });
  workspaceSession.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
  workspaceSession.setPermissionCheckHandler(() => false);
  workspaceSession.webRequest.onBeforeRequest((details, callback) => {
    callback({ cancel: new URL(details.url).origin !== origin });
  });
  workspaceSession.webRequest.onBeforeSendHeaders({ urls: [origin + "/api/*"] }, (details, callback) => {
    callback({ requestHeaders: { ...details.requestHeaders, "X-RetailOS-Desktop": desktopKey } });
  });
  const window = new BrowserWindow({
    title: "RetailOS", width: 1100, height: 760, minWidth: 640, minHeight: 480,
    backgroundColor: "#f4f6f0", show: false, autoHideMenuBar: true,
    webPreferences: {
      session: workspaceSession, sandbox: true, contextIsolation: true, nodeIntegration: false,
      webviewTag: false, devTools: !app.isPackaged,
    },
  });
  window.webContents.on("will-navigate", (event, url) => {
    if (new URL(url).origin !== origin) event.preventDefault();
  });
  window.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  window.webContents.on("will-attach-webview", event => event.preventDefault());
  window.webContents.on("will-redirect", (event, url) => {
    if (new URL(url).origin !== origin) event.preventDefault();
  });
  await window.loadURL(origin);
  record("desktop.rendered");
  if (show) window.show();
  return { window, origin };
}

module.exports = { launch };
