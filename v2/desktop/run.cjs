const { spawn } = require("node:child_process");

function runElectron(args, options = {}) {
  const env = { ...process.env, ...options.env };
  // An Electron-based terminal can export this setting to child applications.
  delete env.ELECTRON_RUN_AS_NODE;
  return spawn(require("electron"), args, { stdio: "inherit", ...options, env });
}

if (require.main === module) {
  const child = runElectron([".", ...process.argv.slice(2)]);
  child.on("error", err => { console.error(err.message); process.exitCode = 1; });
  child.on("close", code => { process.exitCode = code ?? 1; });
}

module.exports = { runElectron };
