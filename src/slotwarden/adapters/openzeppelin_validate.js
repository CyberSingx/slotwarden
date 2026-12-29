// Runs @openzeppelin/upgrades-core on two build-info directories and prints JSON.
// usage: node openzeppelin_validate.js OLD_BUILD_INFO NEW_BUILD_INFO OLD_CONTRACT NEW_CONTRACT
const fs = require('fs');
const os = require('os');
const path = require('path');

const core = process.env.SLOTWARDEN_UPGRADES_CORE || '@openzeppelin/upgrades-core';
const { validateUpgradeSafety } = require(core);

function variable(field) {
  if (!field) return null;
  const type = field.type.item && field.type.item.label;
  return {
    label: field.label,
    type: type || field.type.id,
    slot: field.slot === undefined ? null : String(field.slot),
    offset: field.offset === undefined ? null : field.offset,
    src: field.src,
  };
}

async function main() {
  const [oldDir, newDir, oldName, newName] = process.argv.slice(2);
  // The tool tells directories apart by their last path component, so it must be unique.
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'slotwarden-'));
  const reference = path.join(temporary, 'old-version');
  fs.symlinkSync(oldDir, reference);
  try {
    const report = await validateUpgradeSafety(
      newDir,
      newName,
      `old-version:${oldName}`,
      { requireReference: true },
      [reference],
    );
    const contracts = report.upgradeableContractReports.map(item => ({
      contract: item.contract,
      reference: item.reference || null,
      errors: item.standaloneReport.errors,
      layoutCompared: item.storageLayoutReport !== undefined,
      operations: (item.storageLayoutReport ? item.storageLayoutReport.ops : []).map(op => ({
        kind: op.kind,
        original: variable(op.original),
        updated: variable(op.updated),
      })),
    }));
    process.stdout.write(JSON.stringify({ notes: report.notes || [], contracts }));
  } finally {
    fs.rmSync(temporary, { recursive: true, force: true });
  }
}

main().catch(error => {
  process.stderr.write(String((error && error.message) || error));
  process.exitCode = 1;
});
