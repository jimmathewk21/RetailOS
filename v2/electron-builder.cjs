const path = require("node:path");

const run = process.env.RETAILOS_BUILD_RUN;
if (!run) throw new Error("Start the Windows build with npm run build:windows.");

module.exports = {
  appId: "io.retailos.desktop.preview",
  productName: "RetailOS Preview",
  directories: { output: path.join(run, "artifacts") },
  electronDist: path.join(__dirname, "node_modules", "electron", "dist"),
  files: ["desktop/main.cjs", "desktop/workspace.cjs", "!node_modules/**"],
  extraResources: [{
    from: path.join(run, "runtime"), to: "runtime",
    filter: ["**/*", "!**/__pycache__/**", "!packages/bin/**", "!python/pythonw.exe"],
  }],
  npmRebuild: false,
  electronFuses: {
    runAsNode: false,
    enableNodeOptionsEnvironmentVariable: false,
    enableNodeCliInspectArguments: false,
    onlyLoadAppFromAsar: true,
    enableEmbeddedAsarIntegrityValidation: true,
    grantFileProtocolExtraPrivileges: false,
  },
  win: {
    executableName: "RetailOS",
    icon: path.join(run, "retailos.ico"),
    target: [{ target: "nsis", arch: ["x64"] }],
    signExecutable: false,
  },
  nsis: {
    artifactName: "RetailOS-Setup-${version}-${arch}.${ext}",
    oneClick: false,
    perMachine: false,
    allowElevation: false,
    allowToChangeInstallationDirectory: true,
    include: path.join(__dirname, "installer-options.nsh"),
    createDesktopShortcut: "always",
    createStartMenuShortcut: true,
    deleteAppDataOnUninstall: false,
    differentialPackage: false,
    runAfterFinish: false,
  },
};
