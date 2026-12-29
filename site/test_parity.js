// Сверка JS-движка с Python: node site/test_parity.js <папка с парами name.csv/name.json>
const fs = require("fs"), path = require("path");
const E = require("./src/engine.js");
const dir = process.argv[2] || "/tmp/parity";
let bad = 0;
for (const f of fs.readdirSync(dir).filter((x) => x.endsWith(".csv")).sort()) {
  const name = f.slice(0, -4);
  const py = JSON.parse(fs.readFileSync(path.join(dir, name + ".json"), "utf8"));
  const lr = E.loadTransactions(fs.readFileSync(path.join(dir, f), "utf8"));
  const r = E.analyze(lr.rows);
  let d = 0;
  for (const t of r.tx) {
    const p = py.tx[t.transaction_id];
    const js = [t.risk_score, t.reasons_text, t.mitigations];
    if (JSON.stringify(p) !== JSON.stringify(js)) { if (d < 3) console.log(name, t.transaction_id, "\n  py:", p, "\n  js:", js); d++; }
  }
  for (const a of r.accounts) {
    const p = py.acc[a.account], js = [a.risk_score, a.reasons_text, a.mitigations];
    if (JSON.stringify(p) !== JSON.stringify(js)) { if (d < 6) console.log(name, a.account, "\n  py:", p, "\n  js:", js); d++; }
  }
  if (JSON.stringify(py.chains) !== JSON.stringify(r.chains.map((c) => c.path))) { console.log(name, "chains differ"); d++; }
  console.log(name, d ? `${d} differences` : "identical", `(${r.tx.length} tx, ${r.accounts.length} accounts)`);
  bad += d;
}
process.exit(bad ? 1 : 0);
