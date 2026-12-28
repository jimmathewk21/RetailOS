const { execFileSync } = require("node:child_process");
const { mkdirSync } = require("node:fs");
const path = require("node:path");

function provisionFixture(directory, mode, password) {
  const root = path.resolve(__dirname, "..");
  const python = path.join(root, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
  mkdirSync(directory, { recursive: true });
  execFileSync(python, ["-B", "-c",
    "import sys; from pathlib import Path; from backend.owner_setup import write_verifier; " +
    "write_verifier(Path(sys.argv[1]), sys.argv[2], sys.stdin.read())", directory, mode],
  { cwd: root, input: "setup-" + password });
}

module.exports = { provisionFixture };
