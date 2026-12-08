// Runs the page's pure view logic (the <script id="view-logic"> block of demo/static/index.html) under Node
// against API responses, and prints what the page would show for each one.
//   node view_logic_harness.js <index.html> <samples.json>
const fs = require("fs");
const vm = require("vm");
const html = fs.readFileSync(process.argv[2], "utf8");
const m = html.match(/<script id="view-logic">([\s\S]*?)<\/script>/);
if (!m) throw new Error("view-logic block not found");
const ctx = { module: { exports: {} } };
vm.createContext(ctx);
vm.runInContext(m[1], ctx);
const VL = ctx.module.exports;
const samples = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
const out = {};
for (const [name, v] of Object.entries(samples)) {
  const b = VL.badgeFor(v), hero = VL.heroFor(v), tl = VL.timelineFor(v), act = VL.actionFor(v);
  out[name] = {
    state: VL.stateOf(v), badge: b ? b.label : null, banner: VL.bannerFor(v), hero: hero ? hero.kind : null,
    heroText: hero ? JSON.stringify(hero) : null, layers: VL.layersFor(v), contrast: VL.contrastLine(v),
    ranking: VL.rankingLine(v), timelineTitle: tl.title, timelineEids: tl.items.map(i => i.eid),
    rootEids: tl.items.filter(i => i.root).map(i => i.eid), action: act, details: VL.runDetails(v),
    calls: VL.callNumbers(v), outcome: VL.outcomeOf(v), failure: VL.failureFor(v), setLine: VL.setLine(v), labels: VL.labelsFor(v), abstainSummary: VL.abstainSummary(v),
    hypChip: hero && hero.nHyp != null ? VL.hypCount(hero.nHyp) : null,
    symptomOrigin: VL.symptomOrigin(v), symptomOriginText: VL.symptomOriginText(VL.symptomOrigin(v)),
  };
}
process.stdout.write(JSON.stringify(out));
