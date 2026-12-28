const { app, dialog } = require("electron");
const { mkdirSync } = require("node:fs");
const path = require("node:path");
const { launch } = require("./workspace.cjs");

if (process.platform === "win32") app.setAppUserModelId("io.retailos.desktop.preview");

const workspaceArgument = process.argv.find(argument => argument.startsWith("--workspace="));
if (app.isPackaged && workspaceArgument) {
  process.env.RETAILOS_DATA_DIR = workspaceArgument.slice("--workspace=".length);
  process.env.RETAILOS_MODE = "standalone";
  delete process.env.RETAILOS_WHATSAPP_LIVE;
}
const networkMode = ["master", "store"].includes(process.env.RETAILOS_MODE);
if (networkMode && !process.env.RETAILOS_DATA_DIR) {
  fatal(new Error("Master and Store require a dedicated RETAILOS_DATA_DIR."));
} else if (app.isPackaged || networkMode) {
  const data = process.env.RETAILOS_DATA_DIR ||
    path.join(process.env.LOCALAPPDATA || app.getPath("appData"), "RetailOS", app.getVersion().includes("-") ? "v2-preview" : "v2");
  if (!path.isAbsolute(data)) {
    fatal(new Error("The RetailOS data directory must be an absolute path."));
  } else {
    try {
      const profile = path.join(path.resolve(data), "desktop-profile");
      mkdirSync(profile, { recursive: true });
      app.setPath("userData", profile);
      process.env.RETAILOS_DATA_DIR = path.dirname(profile);
    } catch {
      fatal(new Error("RetailOS could not open the workspace directory. Check its permissions and available space."));
    }
  }
}

function fatal(error) {
  dialog.showErrorBox("RetailOS could not continue", error.message);
  process.exitCode = 1;
  app.quit();
}

const command = process.argv.includes("--stop-workspace") ? "stop" : "open";
if (process.exitCode || !app.requestSingleInstanceLock({ command }) || command === "stop") {
  app.quit();
} else {
  app.on("second-instance", (_event, _argv, _cwd, data) => {
    if (data?.command === "stop") app.quit();
  });
  launch({ onFailure: fatal }).catch(fatal);
}
