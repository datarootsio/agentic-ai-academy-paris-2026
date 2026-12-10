// Vanilla dev client for the data explorer backend.
// Left pane lists the auto-discovered tables; the right pane shows schema + sample
// for the selected table, on-demand column stats, and an ad-hoc read-only SQL editor.

const $ = (id) => document.getElementById(id);

let selected = null; // {dataset, table}
let lastResult = null; // {columns, rows} of the most recent query, for CSV export

// Stringify a cell value for display/export. STRUCT/LIST/MAP columns arrive as
// objects/arrays; JSON.stringify keeps them readable instead of "[object Object]"
// (objects) or losing brackets (arrays). null/undefined render as empty.
function fmtCell(v) {
  if (v === null || v === undefined) return "";
  return typeof v === "object" ? JSON.stringify(v) : String(v);
}

// Escape the four HTML-significant chars so cell values render literally.
function escHtml(s) {
  return s.replace(
    /[&<>"]/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c],
  );
}

// Render {columns, rows} into the <table> with the given id. Cells are stringified
// via fmtCell + escHtml; the full value also goes in `title` so the 360px ellipsis
// truncation stays inspectable on hover (handy for long structs).
function renderTable({ columns, rows }, targetId) {
  const head = "<tr>" + columns.map((c) => `<th>${c}</th>`).join("") + "</tr>";
  const body = rows
    .map(
      (row) =>
        "<tr>" +
        row
          .map((v) => {
            const s = escHtml(fmtCell(v));
            return `<td title="${s}">${s}</td>`;
          })
          .join("") +
        "</tr>",
    )
    .join("");
  $(targetId).innerHTML = head + body;
}

function truncationNote({ row_count, truncated }) {
  return `· ${row_count} row(s)` + (truncated ? " (truncated)" : "");
}

async function getJSON(url) {
  const res = await fetch(url);
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || res.statusText);
  }
  return res.json();
}

// --- left pane: status banner + table tree ---------------------------------

async function loadTables() {
  const status = $("status");
  let data;
  try {
    data = await getJSON("/api/tables");
  } catch (e) {
    status.textContent = `Backend unreachable: ${e.message}`;
    status.classList.add("bad");
    return;
  }
  if (!data.ready) {
    status.textContent = `Not configured: ${data.error || "missing Azure key"}`;
    status.classList.add("bad");
    return;
  }
  const nTables = data.datasets.reduce((n, d) => n + d.tables.length, 0);
  status.textContent = `${data.container} · ${data.datasets.length} datasets · ${nTables} tables`;
  status.classList.remove("bad");
  renderTree(data.datasets);
}

function renderTree(datasets) {
  const tree = $("tree");
  tree.innerHTML = "";
  datasets.forEach((ds) => {
    const group = document.createElement("div");
    group.className = "dataset";
    const h = document.createElement("h2");
    h.textContent = ds.name;
    group.appendChild(h);
    ds.tables.forEach((table) => {
      const row = document.createElement("div");
      row.className = "tbl";
      row.textContent = table;
      row.dataset.dataset = ds.name;
      row.dataset.table = table;
      row.onclick = () => selectTable(ds.name, table, row);
      group.appendChild(row);
    });
    tree.appendChild(group);
  });
}

// --- landing page: catalog overview + per-dataset cards --------------------
// All content is derived from the catalog: the ER diagram is Mermaid generated from
// catalog.yaml's foreign keys (rendered client-side), the guide is the *.guide.md
// served under /catalog/. The only authored strings are UI chrome.

async function loadCatalog() {
  let data;
  try {
    data = await getJSON("/api/catalog");
  } catch {
    return; // backend/catalog unreachable: leave #placeholder, the tree still works
  }
  if (!data.available) return; // graceful degrade — keep the placeholder text

  const root = $("catalog");
  root.innerHTML = "";
  $("placeholder").classList.add("hidden");

  // Overview card — a single muted line, built entirely from catalog.yaml fields.
  const card = document.createElement("div");
  card.className = "card";
  const h = document.createElement("h2");
  h.textContent = "Catalog";
  card.appendChild(h);
  const meta = document.createElement("div");
  meta.className = "muted";
  const bits = [];
  if (data.generated_at) bits.push(`generated ${data.generated_at}`);
  if (data.profiled_from_first_n)
    bits.push(`profiled from first ${data.profiled_from_first_n.toLocaleString()} rows`);
  if (data.stats_note) bits.push(data.stats_note);
  meta.textContent = [data.container, ...bits].filter(Boolean).join(" · ");
  card.appendChild(meta);
  root.appendChild(card);

  data.datasets.forEach((ds) => root.appendChild(datasetCard(ds)));
}

// One .card per dataset: name, counts, description, then a collapsible block with the
// ER diagram (mermaid, or a column table when there are no foreign keys) + the guide.
function datasetCard(ds) {
  const card = document.createElement("div");
  card.className = "card";

  const h = document.createElement("h3");
  h.className = "ds";
  h.textContent = ds.name;
  card.appendChild(h);

  const counts = document.createElement("div");
  counts.className = "muted";
  counts.textContent = `${ds.n_tables} tables · ${ds.n_columns} cols · ${(ds.total_rows || 0).toLocaleString()} rows`;
  card.appendChild(counts);

  if (ds.description) {
    const desc = document.createElement("div");
    desc.className = "ds-desc";
    desc.textContent = ds.description;
    card.appendChild(desc);
  }

  const hasTables = Array.isArray(ds.tables) && ds.tables.length > 0;
  if (ds.has_guide || ds.er || hasTables) {
    const details = document.createElement("details");
    details.className = "guide-wrap";
    const summary = document.createElement("summary");
    summary.textContent = ds.er ? "Guide & ER diagram" : "Guide & tables";
    details.appendChild(summary);

    if (ds.er) {
      const erHost = document.createElement("div");
      erHost.className = "er";
      details.appendChild(erHost);
      renderER(erHost, ds); // async; mermaid rendered from catalog.yaml-derived source
    } else if (hasTables) {
      // No foreign keys (e.g. cord19): list columns as a table, not a one-box "diagram".
      ds.tables.forEach((table) => details.appendChild(columnTable(table)));
    }

    if (ds.has_guide) {
      const host = document.createElement("div");
      details.appendChild(host);
      loadGuide(ds.name, host);
    }
    card.appendChild(details);
  }
  return card;
}

// Lazily load mermaid from the CDN (ESM via dynamic import) and initialise it once.
// Resolves to the mermaid module, or null if the CDN is unreachable — callers then
// skip the diagram, so a blocked CDN never breaks the rest of the tool.
let _mermaid = null;
function getMermaid() {
  if (!_mermaid) {
    _mermaid = import(
      "https://cdn.jsdelivr.net/npm/mermaid@11.15.0/dist/mermaid.esm.min.mjs"
    )
      .then((m) => {
        m.default.initialize({ startOnLoad: false, theme: "neutral" });
        return m.default;
      })
      .catch(() => null);
  }
  return _mermaid;
}

// Render a dataset's ER diagram into `host`. The mermaid source is generated server-side
// from catalog.yaml's foreign keys. mermaid.render is headless (measures in a detached
// node), so it works even though `host` lives inside the collapsed <details>.
async function renderER(host, ds) {
  try {
    const mermaid = await getMermaid();
    if (!mermaid) return;
    const { svg } = await mermaid.render(`er-${ds.name}`, ds.er);
    host.innerHTML = svg;
  } catch {
    // diagram unavailable; the guide, tree, and detail views are unaffected
  }
}

// Build a compact {column, type, description} table for one table — used on the landing
// card for datasets with no foreign keys, in place of a degenerate single-box ER diagram.
function columnTable(table) {
  const wrap = document.createElement("div");
  const caption = document.createElement("div");
  caption.className = "muted ds-table-name";
  caption.textContent = table.name;
  wrap.appendChild(caption);

  const tablewrap = document.createElement("div");
  tablewrap.className = "tablewrap";
  const el = document.createElement("table");
  const cols = ["column", "type", "description"];
  const head = document.createElement("tr");
  cols.forEach((c) => {
    const th = document.createElement("th");
    th.textContent = c;
    head.appendChild(th);
  });
  el.appendChild(head);
  table.columns.forEach((c) => {
    const tr = document.createElement("tr");
    [c.name, c.type, c.description || ""].forEach((v, i) => {
      const td = document.createElement("td");
      const s = v == null ? "" : String(v);
      td.textContent = s;
      td.title = s;
      if (i === 1) td.className = "type"; // tint the type column like the schema view
      tr.appendChild(td);
    });
    el.appendChild(tr);
  });
  tablewrap.appendChild(el);
  wrap.appendChild(tablewrap);
  return wrap;
}

// Fetch a dataset guide and render it (md -> HTML). Wrapped in try/catch so a missing
// guide or an unreachable marked.js CDN degrades to "no guide" without breaking the card.
async function loadGuide(name, host) {
  try {
    const res = await fetch(`/catalog/${name}.guide.md`);
    if (!res.ok) return;
    host.appendChild(renderGuide(await res.text()));
  } catch {
    // description + ER diagram + the rest of the tool still work.
  }
}

// Render guide markdown to a .guide element. Any relative *.svg / *.mmd links and
// <img> are rewritten to /catalog/ (defensive — in-repo guides may link sibling files).
// Guides are trusted in-repo content, so marked output is injected directly (no sanitiser).
function renderGuide(md) {
  const div = document.createElement("div");
  div.className = "guide";
  div.innerHTML = marked.parse(md);
  const isExternal = (url) => /^(https?:)?\/\//.test(url) || url.startsWith("/");
  div.querySelectorAll("a[href]").forEach((a) => {
    const href = a.getAttribute("href");
    if (!isExternal(href) && /\.(svg|mmd)$/i.test(href))
      a.setAttribute("href", `/catalog/${href}`);
  });
  div.querySelectorAll("img[src]").forEach((img) => {
    const src = img.getAttribute("src");
    if (!isExternal(src)) img.setAttribute("src", `/catalog/${src}`);
  });
  return div;
}

// --- table detail: foreign-key joins ---------------------------------------

// Render the Joins card from detail.joins. Outgoing edges read
// "{from_column} → {to_table}.{to_column}"; incoming read
// "{from_table}.{from_column} → {to_column}". The other table is a link.
function renderJoins(detail) {
  const host = $("joins");
  host.innerHTML = "";
  const { outgoing = [], incoming = [] } = detail.joins || {};
  if (!outgoing.length && !incoming.length) {
    const m = document.createElement("div");
    m.className = "muted";
    m.textContent = "No foreign keys (standalone table).";
    host.appendChild(m);
    return;
  }
  if (outgoing.length)
    host.appendChild(
      joinGroup(
        "Outgoing",
        detail.dataset,
        outgoing.map((e) => ({
          before: `${e.from_column} → `,
          table: e.to_table,
          after: `.${e.to_column}`,
        })),
      ),
    );
  if (incoming.length)
    host.appendChild(
      joinGroup(
        "Incoming",
        detail.dataset,
        incoming.map((e) => ({
          before: "",
          table: e.from_table,
          after: `.${e.from_column} → ${e.to_column}`,
        })),
      ),
    );
}

// A labelled group of FK lines; each line's table name links to that table.
function joinGroup(label, dataset, edges) {
  const group = document.createElement("div");
  group.className = "group";
  const title = document.createElement("strong");
  title.textContent = label;
  group.appendChild(title);
  edges.forEach((e) => {
    const line = document.createElement("div");
    line.className = "fk";
    if (e.before) line.append(e.before);
    const link = document.createElement("a");
    link.textContent = e.table;
    link.onclick = () => selectTable(dataset, e.table);
    line.appendChild(link);
    line.append(e.after);
    group.appendChild(line);
  });
  return group;
}

// --- right pane: table detail ----------------------------------------------

async function selectTable(dataset, table, rowEl) {
  document.querySelectorAll(".tbl.active").forEach((e) => e.classList.remove("active"));
  // Invoked from a join link there's no row element — find it so the tree stays in sync.
  if (!rowEl)
    rowEl = document.querySelector(
      `.tbl[data-dataset="${dataset}"][data-table="${table}"]`,
    );
  if (rowEl) rowEl.classList.add("active");
  selected = { dataset, table };

  let detail;
  try {
    detail = await getJSON(`/api/tables/${dataset}/${table}`);
  } catch (e) {
    $("status").textContent = `Error loading ${dataset}.${table}: ${e.message}`;
    $("status").classList.add("bad");
    return;
  }

  $("placeholder").classList.add("hidden");
  $("catalog").classList.add("hidden");
  $("detail").classList.remove("hidden");
  $("detail-name").textContent = `"${detail.dataset}"."${detail.table}"`;
  $("detail-rows").textContent = `${detail.row_count.toLocaleString()} rows`;

  renderTable(
    {
      columns: ["column", "type", "references", "description"],
      rows: detail.schema.map((c) => [
        c.name,
        c.type,
        c.references ? `→ ${c.references}` : "",
        c.description || "",
      ]),
    },
    "schema",
  );
  markTypeColumn("schema");

  renderJoins(detail);

  renderTable(detail.sample, "sample");
  $("sample-info").textContent = truncationNote(detail.sample);

  // reset stats for the new table
  $("stats").innerHTML = "";
  $("stats-info").textContent = "";
  $("stats-btn").disabled = false;

  // prefill the editor with the starter query
  $("sql").value = detail.starter_query;
}

// Tint the "type" column blue in a 2-col [name, type] grid.
function markTypeColumn(targetId) {
  $(targetId)
    .querySelectorAll("tr")
    .forEach((tr) => {
      const cell = tr.children[1];
      if (cell && cell.tagName === "TD") cell.classList.add("type");
    });
}

async function computeStats() {
  if (!selected) return;
  const btn = $("stats-btn");
  btn.disabled = true;
  $("stats-info").textContent = "computing…";
  try {
    const { dataset, table } = selected;
    const data = await getJSON(`/api/tables/${dataset}/${table}/stats`);
    renderTable(
      {
        columns: ["column", "type", "distinct", "nulls", "min", "max"],
        rows: data.columns.map((c) => [c.name, c.type, c.distinct, c.nulls, c.min, c.max]),
      },
      "stats",
    );
    $("stats-info").textContent = `${data.note} · first ${data.sampled_rows.toLocaleString()} rows`;
  } catch (e) {
    $("stats-info").textContent = `error: ${e.message}`;
  } finally {
    btn.disabled = false;
  }
}

// --- ad-hoc SQL ------------------------------------------------------------

async function runQuery() {
  const sql = $("sql").value.trim();
  if (!sql) return;
  const btn = $("run-btn");
  btn.disabled = true;
  $("query-err").classList.add("hidden");
  $("csv-btn").classList.add("hidden");
  $("result-info").textContent = "running…";
  try {
    const res = await fetch("/api/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sql }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || res.statusText);
    renderTable(data, "result");
    lastResult = data;
    $("result-info").textContent = truncationNote(data);
    if (data.row_count > 0) $("csv-btn").classList.remove("hidden");
  } catch (e) {
    $("result").innerHTML = "";
    $("result-info").textContent = "";
    $("query-err").textContent = e.message;
    $("query-err").classList.remove("hidden");
    lastResult = null;
  } finally {
    btn.disabled = false;
  }
}

// --- client-side CSV download ----------------------------------------------

function toCSV({ columns, rows }) {
  const escape = (v) => {
    const s = fmtCell(v);
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const lines = [columns.map(escape).join(",")];
  rows.forEach((row) => lines.push(row.map(escape).join(",")));
  return lines.join("\n");
}

function downloadCSV() {
  if (!lastResult) return;
  const blob = new Blob([toCSV(lastResult)], { type: "text/csv" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = (selected ? `${selected.dataset}_${selected.table}` : "query") + ".csv";
  a.click();
  URL.revokeObjectURL(url);
}

$("stats-btn").onclick = computeStats;
$("run-btn").onclick = runQuery;
$("csv-btn").onclick = downloadCSV;

loadTables();
loadCatalog();
