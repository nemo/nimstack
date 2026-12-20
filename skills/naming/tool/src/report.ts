import type { ResultRow, RunResult } from "./pipeline.ts";

const esc = (s: unknown) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);

const csvCell = (v: unknown) => {
  let s = String(v ?? "");
  // model-written text must not run as a spreadsheet formula
  if (/^[=+\-@\t\r]/.test(s)) s = `'${s}`;
  return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
};

export function renderCsv(rows: ResultRow[]): string {
  const header = [
    "rank", "name", "domain", "tier", "confirmed", "premium", "price", "currency", "vendor",
    "judge_total", "fit", "memorability", "radio", "distinctiveness", "judge_tm_risk",
    "tm_level", "tm_hits", "model_count", "models", "angles", "rounds", "judge_rationale",
  ];
  const lines = rows.map((r) =>
    [
      r.rank, r.name, r.domain, r.tier, r.verdict.confirmed, r.verdict.premium,
      r.verdict.price?.amount ?? "", r.verdict.price?.currency ?? "", r.verdict.price?.vendor ?? "",
      r.score?.total ?? "", r.score?.fit ?? "", r.score?.memorability ?? "", r.score?.radio ?? "",
      r.score?.distinctiveness ?? "", r.score?.trademarkRisk ?? "",
      r.trademark?.level ?? "", r.trademark?.hits.map((h) => h.mark).join("; ") ?? "",
      r.modelCount, r.models.join("; "), r.angles.join("; "), r.rounds.join(";"), r.score?.rationale ?? "",
    ]
      .map(csvCell)
      .join(","),
  );
  return [header.join(","), ...lines].join("\n") + "\n";
}

const shortModel = (id: string) => id.split("/")[1] ?? id;

function tierLabel(r: ResultRow): string {
  if (r.tier === "available") return r.verdict.confirmed ? "Available" : "Likely available";
  if (r.tier === "buyable") return r.verdict.premium ? "Premium" : "For sale";
  return r.tier === "taken" ? "Taken" : "Unknown";
}

function priceCell(r: ResultRow): string {
  const p = r.verdict.price;
  if (p) return `${esc(p.currency)} ${p.amount.toLocaleString("en-US")} <span class="dim">${esc(p.vendor)}</span>`;
  if (r.tier === "available") return '<span class="dim">reg fee</span>';
  if (r.tier === "buyable") return '<span class="dim">ask</span>';
  return "";
}

function tmCell(r: ResultRow): string {
  const t = r.trademark;
  if (!t) return '<span class="dim">–</span>';
  if (t.level === "clear") return '<span class="tm clear">clear</span>';
  const hits = t.hits
    .slice(0, 4)
    .map((h) => (h.url ? `<a href="${esc(h.url)}" target="_blank" rel="noopener">${esc(h.mark)}</a>` : esc(h.mark)) + ` <span class="dim">(${h.classes.join(",")})</span>`)
    .join(", ");
  return `<span class="tm ${t.level}">${t.level}</span> ${hits}`;
}

function row(r: ResultRow): string {
  const s = r.score;
  const links =
    r.tier === "taken"
      ? `<a href="https://lookup.icann.org/en/lookup?name=${esc(r.domain)}" target="_blank" rel="noopener">whois</a>`
      : `<a href="https://www.namecheap.com/domains/registration/results/?domain=${esc(r.domain)}" target="_blank" rel="noopener">register</a>`;
  return `<tr data-tier="${esc(r.tier)}">
<td class="num">${r.rank}</td>
<td class="name">${esc(r.name)}<div class="dim">${esc(r.domain)}</div></td>
<td><span class="tier t-${esc(r.tier)}">${tierLabel(r)}</span></td>
<td>${priceCell(r)}</td>
<td class="num" data-v="${s?.total ?? -1}">${s ? s.total.toFixed(2) : '<span class="dim">–</span>'}</td>
<td class="num dim">${s ? `${s.fit}/${s.memorability}/${s.radio}/${s.distinctiveness}` : ""}</td>
<td>${tmCell(r)}${s?.trademarkRisk ? ' <span class="tm flag" title="judge thinks this resembles a known brand">judge risk</span>' : ""}</td>
<td class="num" data-v="${r.modelCount}">${r.modelCount}</td>
<td class="small">${esc(r.models.map(shortModel).join(", "))}<div class="dim">${esc(r.angles.join(" · "))}${r.rounds.some((x) => x > 0) ? ` · refine ${esc(r.rounds.filter((x) => x > 0).join(","))}` : ""}</div></td>
<td class="small">${esc(s?.rationale ?? r.rationales[0] ?? "")}</td>
<td class="small">${links}</td>
</tr>`;
}

function table(title: string, rows: ResultRow[], open = true): string {
  if (rows.length === 0) return `<section><h2>${esc(title)} <span class="count">0</span></h2><p class="dim">None.</p></section>`;
  return `<section><details ${open ? "open" : ""}><summary><h2>${esc(title)} <span class="count">${rows.length}</span></h2></summary>
<table class="sortable"><thead><tr>
<th data-sort="num">#</th><th data-sort="text">Name</th><th data-sort="text">.com</th><th>Price</th>
<th data-sort="num">Score</th><th title="fit / memorability / radio / distinctiveness">F/M/R/D</th><th>USPTO</th>
<th data-sort="num" title="how many models produced this name">Models</th><th>Source</th><th>Rationale</th><th></th>
</tr></thead><tbody>${rows.map(row).join("")}</tbody></table></details></section>`;
}

export function renderHtml(run: RunResult): string {
  const rows = run.rows;
  const isConflict = (r: ResultRow) => r.trademark?.level === "conflict";
  const available = rows.filter((r) => r.tier === "available" && !isConflict(r));
  const buyable = rows.filter((r) => r.tier === "buyable" && !isConflict(r));
  const conflicts = rows.filter((r) => (r.tier === "available" || r.tier === "buyable") && isConflict(r));
  const taken = rows.filter((r) => r.tier === "taken" || r.tier === "unknown");
  const pct = Math.min(100, (run.spentUsd / run.capUsd) * 100);

  return `<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>${esc(run.title)}: naming report</title>
<style>
:root{--bg:#fbfaf7;--fg:#1d1c1a;--dim:#77726a;--line:#e6e2da;--ok:#1f7a4d;--warn:#a86b00;--bad:#b42318;--accent:#3d5afe}
@media (prefers-color-scheme:dark){:root{--bg:#141413;--fg:#ecebe6;--dim:#99948a;--line:#2c2b28;--ok:#4cc38a;--warn:#e0a43a;--bad:#f0645a;--accent:#8c9eff}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.45 ui-sans-serif,system-ui,-apple-system,Segoe UI,sans-serif}
main{max-width:1400px;margin:0 auto;padding:32px 24px 64px}h1{font-size:26px;margin:0 0 4px}h2{display:inline;font-size:18px}
.dim{color:var(--dim)}.small{font-size:12.5px}.count{font-weight:400;color:var(--dim);font-size:14px;margin-left:6px}
.stats{display:flex;flex-wrap:wrap;gap:24px;margin:20px 0 8px}.stat b{display:block;font-size:22px;font-variant-numeric:tabular-nums}
.bar{height:6px;background:var(--line);border-radius:3px;overflow:hidden;width:220px;margin-top:6px}.bar i{display:block;height:100%;background:var(--accent)}
section{margin-top:28px}summary{cursor:pointer;list-style:none;padding:6px 0}summary::-webkit-details-marker{display:none}
table{width:100%;border-collapse:collapse;margin-top:8px}th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-weight:600;font-size:12px;color:var(--dim);position:sticky;top:0;background:var(--bg);cursor:default}th[data-sort]{cursor:pointer}
th[data-sort]:hover{color:var(--fg)}.num{text-align:right;font-variant-numeric:tabular-nums}.name{font-weight:600;font-size:15px}
.tier{font-size:12px;padding:2px 7px;border-radius:10px;border:1px solid currentColor;white-space:nowrap}
.t-available{color:var(--ok)}.t-buyable{color:var(--warn)}.t-taken,.t-unknown{color:var(--dim)}
.tm{font-size:11.5px;padding:1px 6px;border-radius:8px;border:1px solid currentColor}.tm.clear{color:var(--ok)}.tm.flag{color:var(--warn)}.tm.conflict{color:var(--bad)}
a{color:var(--accent)}.disclaimer{border:1px solid var(--line);border-radius:6px;padding:8px 12px;margin:16px 0;color:var(--dim);font-size:13px}
ul.notes{margin:6px 0 0;padding-left:18px;color:var(--dim)}.angles{columns:2;gap:32px}.angles li{break-inside:avoid;margin-bottom:6px}
</style></head><body><main>
<h1>${esc(run.title)}</h1>
<div class="dim">Run <code>${esc(run.runDir)}</code> · generated ${esc(new Date().toISOString().slice(0, 16).replace("T", " "))} UTC</div>
<div class="stats">
<div class="stat"><span class="dim">Available .com</span><b>${available.length}</b></div>
<div class="stat"><span class="dim">Buyable</span><b>${buyable.length}</b></div>
<div class="stat"><span class="dim">TM conflicts</span><b>${conflicts.length}</b></div>
<div class="stat"><span class="dim">Taken</span><b>${taken.length}</b></div>
<div class="stat"><span class="dim">Spend</span><b>$${run.spentUsd.toFixed(3)} <span class="dim" style="font-size:14px">of $${run.capUsd}</span></b><div class="bar"><i style="width:${pct.toFixed(1)}%"></i></div></div>
<div class="stat"><span class="dim">Domain checks</span><b>${run.domainChecksUsed}</b></div>
</div>
<p class="disclaimer">USPTO results (${esc(run.trademarkSource)}, classes ${esc(run.trademarkClasses.join(", ") || "all")}) show possible conflicts, not legal clearance. Have counsel run a full search before you commit to a name.</p>
${run.notes.length || run.budgetStops.length || run.droppedAngles.length ? `<ul class="notes">
${run.budgetStops.map((p) => `<li>Budget stopped the <b>${esc(p)}</b> phase early.</li>`).join("")}
${run.droppedAngles.length ? `<li>Angles dropped for budget: ${esc(run.droppedAngles.join(", "))}</li>` : ""}
${run.notes.map((n) => `<li>${esc(n)}</li>`).join("")}
</ul>` : ""}
${table("Available", available)}
${table("Buyable (premium or aftermarket)", buyable)}
${table("Trademark conflicts", conflicts, false)}
${table("Taken", taken, false)}
<section><details><summary><h2>Angles <span class="count">${run.angles.length}</span></h2></summary>
<ul class="angles">${run.angles.map((a) => `<li><b>${esc(a.title)}</b>: ${esc(a.description)} <span class="dim">(${esc(a.proposedBy.map(shortModel).join(", "))})</span></li>`).join("")}</ul></details></section>
<section><details><summary><h2>Models <span class="count">${run.roster.length}</span></h2></summary>
<p class="small">${run.roster.map((m) => esc(m) + (run.disabledModels.includes(m) ? ' <span class="tm conflict">disabled</span>' : "")).join(" · ")}<br><span class="dim">Judge: ${esc(run.judgeModel)}</span></p></details></section>
</main>
<script>
document.querySelectorAll("table.sortable").forEach(function(t){
  t.querySelectorAll("th[data-sort]").forEach(function(th,i){
    var asc=false;
    th.addEventListener("click",function(){
      var idx=Array.prototype.indexOf.call(th.parentNode.children,th),body=t.tBodies[0];
      var rows=Array.prototype.slice.call(body.rows);asc=!asc;
      rows.sort(function(a,b){
        var x=a.cells[idx],y=b.cells[idx];
        if(th.dataset.sort==="num"){var vx=parseFloat(x.dataset.v||x.textContent),vy=parseFloat(y.dataset.v||y.textContent);return asc?vx-vy:vy-vx;}
        return asc?x.textContent.localeCompare(y.textContent):y.textContent.localeCompare(x.textContent);
      });
      rows.forEach(function(r){body.appendChild(r);});
    });
  });
});
</script>
</body></html>
`;
}
