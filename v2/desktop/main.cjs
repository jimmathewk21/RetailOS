const { app, dialog } = require("electron");
const { launch } = require("./workspace.cjs");

function fatal(error) {
  dialog.showErrorBox("RetailOS could not continue", error.message);
  process.exitCode = 1;
  app.quit();
}

const command = process.argv.includes("--stop-workspace") ? "stop" : "open";
if (!app.requestSingleInstanceLock({ command }) || command === "stop") {
  app.quit();
} else {
  app.on("second-instance", (_event, _argv, _cwd, data) => {
    if (data?.command === "stop") app.quit();
  });
  launch({ onFailure: fatal }).catch(fatal);
}
