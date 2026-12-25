"""100% Python-stdlib localhost Web UI for JobFinder configuration, 2-mode filtering & cost simulation.

Run via:
    job-finder --web
    job-finder web
    job-finder-web --port 8765
"""
import argparse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from urllib.parse import parse_qs, unquote, urlsplit
import webbrowser

import config_store
import search_runner
from cost_optimizer import estimate_pipeline_savings
from criteria_engine import filter_offers

MAX_BODY_BYTES = 1_048_576  # 1 MB


_SAMPLE_CACHE: dict[str, object] = {"key": None, "data": []}


def _sample_offers() -> list[dict]:
    """Load the 37 sample offers from evals/offers.json for live filter simulation (mtime-cached)."""
    path = config_store.project_dir() / "evals" / "offers.json"
    try:
        st = path.stat()
    except OSError:
        return []
    cache_key = (str(path), st.st_mtime_ns, st.st_size)
    if _SAMPLE_CACHE["key"] == cache_key and isinstance(_SAMPLE_CACHE["data"], list):
        return [dict(o) for o in _SAMPLE_CACHE["data"]]
    try:
        offers = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    for i, offer in enumerate(offers, 1):
        offer.setdefault("id", f"https://sample.local/{i}")
        offer.setdefault("link", f"https://sample.local/{i}")
    _SAMPLE_CACHE["key"] = cache_key
    _SAMPLE_CACHE["data"] = offers
    return [dict(o) for o in offers]


def _reload_configuration_module() -> None:
    """Refresh in-memory configuration constants if configuration.py was already imported."""
    import sys  # noqa: PLC0415

    cfg = sys.modules.get("configuration")
    if cfg is None:
        return
    try:
        bundle = config_store.load_all_config()
        cfg.SETTINGS.clear()
        cfg.SETTINGS.update(bundle["settings"])
        cfg._set_constants()
        cfg.ALL_WEBSITES = list(bundle["websites"])
        cfg.WEBSITES = list(bundle["websites"])
    except Exception:
        pass


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>JobFinder — Config, 2-Mode Filters & Cost Optimizer</title>
<style>
  :root {
    --bg: #0f141d;
    --surface: #171f2e;
    --surface-2: #1e283b;
    --border: #2c3a52;
    --text: #e8eef8;
    --muted: #93a4be;
    --accent: #4f8cff;
    --accent-soft: rgba(79, 140, 255, 0.16);
    --mandatory: #f97316;
    --mandatory-soft: rgba(249, 115, 22, 0.16);
    --ok: #22c55e;
    --ok-soft: rgba(34, 197, 94, 0.16);
    --danger: #ef4444;
    --danger-soft: rgba(239, 68, 68, 0.15);
    --radius: 12px;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.45;
  }
  header {
    position: sticky; top: 0; z-index: 20;
    background: rgba(15, 20, 29, 0.92);
    backdrop-filter: blur(10px);
    border-bottom: 1px solid var(--border);
    padding: 14px 24px;
    display: flex; align-items: center; justify-content: space-between; gap: 16px; flex-wrap: wrap;
  }
  .brand { display: flex; align-items: center; gap: 12px; }
  .brand h1 { margin: 0; font-size: 1.2rem; letter-spacing: -0.02em; }
  .pill-info {
    font-size: 0.78rem; color: var(--muted);
    background: var(--surface-2); border: 1px solid var(--border);
    padding: 3px 10px; border-radius: 999px;
  }
  .header-actions { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .dirty-badge {
    display: none; font-size: 0.8rem; color: #fbbf24;
    background: rgba(251, 191, 36, 0.15); border: 1px solid rgba(251, 191, 36, 0.4);
    padding: 4px 10px; border-radius: 999px;
  }
  .dirty-badge.visible { display: inline-block; }
  button {
    cursor: pointer; font: inherit; border-radius: 8px;
    border: 1px solid var(--border); background: var(--surface-2); color: var(--text);
    padding: 8px 14px; font-weight: 500; transition: all 0.15s ease;
  }
  button:hover { border-color: var(--accent); }
  button:disabled { opacity: 0.42; cursor: not-allowed; }
  button:disabled:hover { border-color: var(--border); filter: none; }
  button.primary {
    background: var(--accent); border-color: var(--accent); color: #fff; font-weight: 600;
  }
  button.primary:hover { filter: brightness(1.08); }
  button.danger { background: var(--danger-soft); border-color: rgba(239,68,68,0.4); color: #fca5a5; }
  button.sm { padding: 4px 10px; font-size: 0.82rem; }
  main { max-width: 1240px; margin: 0 auto; padding: 20px 24px 64px; }
  .tabs {
    display: flex; gap: 8px; flex-wrap: wrap;
    border-bottom: 1px solid var(--border); padding-bottom: 12px; margin-bottom: 20px;
  }
  .tab {
    background: transparent; border: 1px solid transparent; color: var(--muted); padding: 8px 14px;
  }
  .tab.active {
    background: var(--accent-soft); border-color: var(--accent); color: var(--text); font-weight: 600;
  }
  .panel { display: none; }
  .panel.active { display: block; }
  .banner {
    padding: 12px 16px; border-radius: var(--radius); margin-bottom: 16px;
    display: none; font-size: 0.92rem;
  }
  .banner.show { display: block; }
  .banner.ok { background: var(--ok-soft); border: 1px solid rgba(34,197,94,0.4); color: #bbf7d0; }
  .banner.err { background: var(--danger-soft); border: 1px solid rgba(239,68,68,0.5); color: #fecaca; }
  .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 16px; }
  .card {
    background: var(--surface); border: 1px solid var(--border);
    border-radius: var(--radius); padding: 16px;
  }
  .card.mandatory-card { border-color: rgba(249, 115, 22, 0.55); }
  .card-head {
    display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; margin-bottom: 10px;
  }
  .card-title { font-weight: 600; font-size: 1rem; margin: 0; }
  .card-sub { font-size: 0.8rem; color: var(--muted); margin-top: 2px; }
  .mode-switch {
    display: inline-flex; background: var(--bg); border: 1px solid var(--border);
    border-radius: 8px; padding: 2px; flex-shrink: 0;
  }
  .mode-btn {
    border: none; background: transparent; color: var(--muted);
    padding: 5px 10px; font-size: 0.78rem; border-radius: 6px; font-weight: 600;
  }
  .mode-btn.active-pref { background: var(--accent); color: #fff; }
  .mode-btn.active-mand { background: var(--mandatory); color: #fff; }
  .mode-hint {
    font-size: 0.78rem; padding: 5px 9px; border-radius: 6px; margin-bottom: 10px;
  }
  .mode-hint.pref { background: var(--accent-soft); color: #bfdbfe; }
  .mode-hint.mand { background: var(--mandatory-soft); color: #fed7aa; }
  label { display: block; font-size: 0.82rem; color: var(--muted); margin-bottom: 4px; }
  input[type="text"], input[type="number"], textarea, select {
    width: 100%; background: var(--bg); color: var(--text);
    border: 1px solid var(--border); border-radius: 8px;
    padding: 8px 10px; font: inherit; font-size: 0.92rem;
  }
  input:focus, textarea:focus, select:focus { outline: none; border-color: var(--accent); }
  textarea { min-height: 76px; resize: vertical; }
  .row { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin-top: 10px; }
  .weight-box { display: flex; align-items: center; gap: 8px; font-size: 0.82rem; color: var(--muted); }
  .weight-box input[type="range"] { width: 110px; }
  .chips { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 6px; }
  .chip {
    display: inline-flex; align-items: center; gap: 6px;
    background: var(--surface-2); border: 1px solid var(--border);
    padding: 4px 10px; border-radius: 999px; font-size: 0.84rem;
  }
  .chip button {
    border: none; background: transparent; color: var(--muted); padding: 0 2px; font-size: 0.9rem;
  }
  .chip button:hover { color: var(--danger); }
  .toggle-pill {
    display: inline-flex; align-items: center; gap: 6px;
    background: var(--bg); border: 1px solid var(--border);
    padding: 6px 12px; border-radius: 999px; font-size: 0.84rem; cursor: pointer;
    user-select: none;
  }
  .toggle-pill input { width: auto; margin: 0; }
  .stats-grid {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin-bottom: 16px;
  }
  .stat {
    background: var(--surface); border: 1px solid var(--border);
    border-radius: var(--radius); padding: 14px;
  }
  .stat-val { font-size: 1.55rem; font-weight: 700; }
  .stat-lbl { font-size: 0.8rem; color: var(--muted); }
  table { width: 100%; border-collapse: collapse; font-size: 0.86rem; }
  th, td { text-align: left; padding: 9px 10px; border-bottom: 1px solid var(--border); vertical-align: top; }
  th { color: var(--muted); font-weight: 600; font-size: 0.78rem; text-transform: uppercase; letter-spacing: 0.04em; }
  .badge {
    display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 0.74rem; font-weight: 600;
  }
  .badge-keep { background: var(--ok-soft); color: #86efac; }
  .badge-rej { background: var(--danger-soft); color: #fca5a5; }
  .badge-llm { background: var(--accent-soft); color: #93c5fd; }
  .search-warning { border: 1px solid rgba(249,115,22,0.5); background: var(--mandatory-soft); border-radius: var(--radius); padding: 12px 14px; font-size: 0.88rem; line-height: 1.5; }
  .search-log { background: var(--bg); border: 1px solid var(--border); border-radius: var(--radius); padding: 10px 12px;
    height: 460px; overflow: auto; font-family: ui-monospace, Consolas, monospace; font-size: 0.8rem; margin-top: 12px; }
  .log-line { display: flex; gap: 10px; padding: 2px 0; white-space: pre-wrap; word-break: break-word; }
  .log-time { color: var(--muted); flex: none; }
  .log-lvl { flex: none; width: 64px; font-weight: 700; }
  .lvl-info .log-lvl { color: var(--accent); }
  .lvl-step { margin-top: 6px; } .lvl-step .log-lvl, .lvl-step span:last-child { color: var(--ok); font-weight: 700; }
  .lvl-warning .log-lvl, .lvl-warning span:last-child { color: var(--mandatory); }
  .lvl-error .log-lvl, .lvl-error span:last-child { color: var(--danger); }
  .report-pre {
    background: var(--bg); border: 1px solid var(--border); border-radius: var(--radius);
    padding: 14px; white-space: pre-wrap; max-height: 460px; overflow: auto; font-size: 0.84rem;
  }
  .preset-bar {
    display: flex; gap: 8px; align-items: center; flex-wrap: wrap;
    background: var(--surface); border: 1px solid var(--border);
    border-radius: var(--radius); padding: 12px 14px; margin-bottom: 16px;
  }
  .preset-bar select { width: auto; min-width: 240px; }
</style>
</head>
<body>
<header>
  <div class="brand">
    <h1>JobFinder Config &amp; Filter Studio</h1>
    <span class="pill-info" id="data-dir-pill">Loading...</span>
  </div>
  <div class="header-actions">
    <span class="dirty-badge" id="dirty-badge">Unsaved changes</span>
    <button type="button" id="btn-go-search">Search Online (AI)</button>
    <button type="button" id="btn-simulate">Simulate Filters (37 offers)</button>
    <button type="button" id="btn-reload">Reload from Disk</button>
    <button type="button" class="primary" id="btn-save">Save Config</button>
  </div>
</header>

<main>
  <div class="banner" id="banner"></div>

  <div class="preset-bar">
    <strong style="font-size:0.88rem;">Profile:</strong>
    <select id="profile-select" aria-label="Profile"></select>
    <code id="profile-run-hint" style="font-size:0.8rem;"></code>
    <input type="text" id="new-profile-name" placeholder="New profile name, e.g. cpp" style="width:200px;">
    <button type="button" class="sm" id="btn-new-profile" title="Creates YourData/user_profile_NAME.toml as a copy of the selected profile">New Profile</button>
  </div>

  <div class="preset-bar">
    <strong style="font-size:0.88rem;">Search Preset:</strong>
    <select id="preset-select" aria-label="Search preset"></select>
    <button type="button" class="sm" id="btn-apply-preset">Apply Preset</button>
    <input type="text" id="new-preset-name" placeholder="New preset name..." style="width:180px;">
    <button type="button" class="sm" id="btn-save-preset">Save as Preset</button>
    <button type="button" class="sm danger" id="btn-delete-preset">Delete Custom</button>
  </div>

  <div class="tabs" role="tablist">
    <button type="button" class="tab active" data-tab="criteria">1. Profile &amp; 2-Mode Criteria</button>
    <button type="button" class="tab" data-tab="advanced">2. Advanced Search Filters</button>
    <button type="button" class="tab" data-tab="settings">3. Settings &amp; Job Boards</button>
    <button type="button" class="tab" data-tab="simulator">4. Live Filter &amp; Cost Simulator</button>
    <button type="button" class="tab" data-tab="search">5. Search Online</button>
    <button type="button" class="tab" data-tab="reports">6. Reports</button>
  </div>

  <!-- TAB 1: Profile & 2-Mode Criteria -->
  <section class="panel active" id="tab-criteria">
    <div class="grid-2" id="core-criteria-grid"></div>
    <details class="card" style="margin-top:16px;">
      <summary class="card-title">File contents: <span id="profile-file-name"></span> (as saved on disk)</summary>
      <pre class="report-pre" id="profile-file-text" style="margin-top:12px;"></pre>
    </details>
  </section>

  <!-- TAB 2: Advanced Search Filters -->
  <section class="panel" id="tab-advanced">
    <div class="grid-2" id="advanced-filters-grid"></div>
  </section>

  <!-- TAB 3: Settings & Websites -->
  <section class="panel" id="tab-settings">
    <div class="grid-2">
      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">Search Limits &amp; LLM Models (settings.toml)</h2>
            <div class="card-sub">Every value in YourData/settings.toml is editable and validated before saving.</div>
          </div>
        </div>
        <div style="display:grid; gap:12px;">
          <div>
            <label for="set-offers-to-scrape">offers_to_scrape (total offers across all boards)</label>
            <input type="number" id="set-offers-to-scrape" min="1" step="1">
          </div>
          <div>
            <label for="set-batch">batch (1 = the first offers_to_scrape offers, 2 and later = the next ones this profile was not given since batch 1): <span id="batch-range"></span></label>
            <input type="number" id="set-batch" min="1" step="1">
          </div>
          <div>
            <label for="set-offers-in-report">offers_in_report (kept &amp; described in report)</label>
            <input type="number" id="set-offers-in-report" min="1" step="1">
          </div>
          <div>
            <label for="set-offers-in-list">offers_in_list (best offers kept in all, max 100; past offers_in_report they go to a second file without summary; empty = same as offers_in_report)</label>
            <input type="number" id="set-offers-in-list" min="1" max="100" step="1" placeholder="same as offers_in_report">
          </div>
          <div>
            <label for="set-min-offers">min_offers_for_report (minimum needed to write report)</label>
            <input type="number" id="set-min-offers" min="1" step="1">
          </div>
          <div>
            <label for="set-max-pages">max_pages_per_board (pages per listing URL)</label>
            <input type="number" id="set-max-pages" min="1" step="1">
          </div>
          <div>
            <label for="set-preselection-model">llm.preselection_model ("fast", "strong", or model name)</label>
            <input type="text" id="set-preselection-model">
          </div>
          <div>
            <label for="set-analysis-model">llm.analysis_model ("fast", "strong", or model name)</label>
            <input type="text" id="set-analysis-model">
          </div>
          <div>
            <label for="set-offer-cache-dir">offer_cache_dir (60-day cache of strong-model evaluated offers; empty = backup321 common/projects/JobFinder/YourData/ if present, else YourData/)</label>
            <input type="text" id="set-offer-cache-dir" placeholder="auto (backup321 common/projects/JobFinder/YourData/ or YourData/)">
            <div id="offer-cache-hint" style="font-size:0.78rem; color:var(--muted); margin-top:4px;"></div>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">Job Boards (websites.toml)</h2>
            <div class="card-sub">Bare domains only (e.g. bulldogjob.pl, justjoin.it). Listing pages are learned automatically.</div>
          </div>
        </div>
        <div class="row" style="margin-top:0;">
          <input type="text" id="website-input" placeholder="e.g. nofluffjobs.com" style="flex:1;">
          <button type="button" id="btn-add-website">Add Board</button>
        </div>
        <div class="chips" id="websites-list" style="margin-top:12px;"></div>
        <div style="margin-top:14px;">
          <label>Quick-add popular Polish IT job boards:</label>
          <div class="chips" id="quick-boards"></div>
        </div>
      </div>
    </div>
  </section>

  <!-- TAB 4: Live Filter & Cost Simulator -->
  <section class="panel" id="tab-simulator">
    <div class="stats-grid" id="sim-stats"></div>
    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">Algorithmic Pre-LLM Filter Dry-Run (evals/offers.json — 37 offers)</h2>
          <div class="card-sub">Tests your current unsaved Preference vs Mandatory settings deterministically with 0 LLM calls.</div>
        </div>
        <div class="row" style="margin-top:0;">
          <button type="button" class="sm active" id="sim-filter-all">All</button>
          <button type="button" class="sm" id="sim-filter-kept">Kept</button>
          <button type="button" class="sm" id="sim-filter-rejected">Rejected</button>
          <button type="button" class="primary sm" id="btn-run-sim-2">Refresh Simulation</button>
        </div>
      </div>
      <div style="overflow-x:auto;">
        <table>
          <thead>
            <tr>
              <th>Decision</th>
              <th>Role &amp; Company</th>
              <th>Tech / Salary / Location / Mode</th>
              <th>Algo Details (Rejection Reasons / Preference Score / LLM Deferred)</th>
            </tr>
          </thead>
          <tbody id="sim-table-body"></tbody>
        </table>
      </div>
    </div>
  </section>

  <!-- TAB 5: Reports -->
  <section class="panel" id="tab-search">
    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">Online Search (real job boards + AI calls)</h2>
          <div class="card-sub" id="search-what"></div>
        </div>
      </div>
      <div class="search-warning">
        <strong>This searches online and uses the AI.</strong> It scrapes the job boards in websites.toml on the internet,
        then sends the offers to the AI chosen when installing (LLM calls that use your AI plan or credits), and saves a
        report in FoundJobs/. It usually takes 5&ndash;30 minutes. It uses the selected profile and settings <em>as saved on disk</em>.
        The Live Filter Simulator (tab 4) is the free, offline check.
      </div>
      <div style="display:flex; gap:10px; align-items:center; margin-top:12px; flex-wrap:wrap;">
        <button type="button" class="primary" id="btn-start-search">Start Online Search (uses AI / LLM calls)</button>
        <button type="button" class="danger" id="btn-stop-search" style="display:none;">Stop Search</button>
        <strong id="search-state" style="font-size:0.9rem;"></strong>
      </div>
      <div id="search-result" style="display:none; margin-top:12px; gap:10px; align-items:center;">
        <span id="search-report-name" style="font-size:0.9rem;"></span>
        <button type="button" class="primary" id="btn-view-report">View Report</button>
        <button type="button" id="btn-download-report">Download Report</button>
        <span id="search-list-name" style="font-size:0.9rem; margin-left:12px;"></span>
        <button type="button" id="btn-view-list">View List</button>
        <button type="button" id="btn-download-list">Download List</button>
      </div>
      <div class="search-log" id="search-log" aria-live="polite"></div>
      <pre class="report-pre" id="search-report" style="display:none; margin-top:12px;"></pre>
    </div>
  </section>

  <section class="panel" id="tab-reports">
    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">Generated Reports (FoundJobs/)</h2>
          <div class="card-sub">Select a saved report to read it right here.</div>
        </div>
      </div>
      <div class="chips" id="reports-list"></div>
      <pre class="report-pre" id="report-viewer" style="margin-top:12px;">No report selected.</pre>
    </div>
  </section>
</main>

<script>
const state = {
  settings: null,
  websites: [],
  profile: null,
  profileName: "",   // "" = user_profile.toml, "cpp" = user_profile_cpp.toml
  profiles: [""],
  presets: {},
  reports: [],
  dirty: false,
};

const QUICK_BOARDS = ["bulldogjob.pl", "justjoin.it", "nofluffjobs.com", "pracuj.pl", "theprotocol.it", "solid.jobs"];
const SENIORITY_OPTIONS = ["intern", "junior", "mid", "senior", "lead"];
const WORK_MODE_OPTIONS = [{ id: "remote", label: "Remote" }, { id: "hybrid", label: "Hybrid" }, { id: "office", label: "Office" }];
const CONTRACT_OPTIONS = [
  { id: "b2b", label: "B2B" },
  { id: "uop", label: "UoP (Permanent)" },
  { id: "uz", label: "UZ (Mandate)" },
  { id: "uod", label: "UoD (Task)" },
];

const CORE_META = [
  { key: "stanowisko", title: "Role / Job Title (stanowisko)", kind: "text", placeholder: "e.g. Junior Python Developer" },
  { key: "technologie", title: "Technologies (technologie)", kind: "list", placeholder: "Comma-separated: Python, SQL, Django, Docker" },
  { key: "wynagrodzenie", title: "Salary Expectation (wynagrodzenie)", kind: "text", placeholder: "e.g. 8000 PLN b2b lub umowa o pracę" },
  { key: "lokalizacja", title: "Location / City (lokalizacja)", kind: "text", placeholder: "e.g. Wrocław" },
  { key: "tryb_pracy", title: "Work Mode (tryb_pracy)", kind: "modes" },
  { key: "preferencje", title: "Additional Preferences (preferencje)", kind: "textarea", placeholder: "Free-text preferences (mentoring, domain, team size...)" },
];

function escapeHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[c]));
}

function showBanner(msg, type = "ok") {
  const el = document.getElementById("banner");
  el.className = "banner show " + type;
  el.textContent = msg;
}

function clearBanner() {
  const el = document.getElementById("banner");
  el.className = "banner";
  el.textContent = "";
}

function setDirty(val) {
  state.dirty = val;
  document.getElementById("dirty-badge").classList.toggle("visible", val);
}

function ensureCriterion(key) {
  if (!state.profile.criteria) state.profile.criteria = {};
  if (!state.profile.criteria[key]) state.profile.criteria[key] = { mode: "preference", weight: 20 };
  return state.profile.criteria[key];
}

function renderModeSwitch(key) {
  const cfg = ensureCriterion(key);
  const isMand = cfg.mode === "mandatory";
  const hint = isMand
    ? (key === "lokalizacja"
        ? `<div class="mode-hint mand">Mandatory: rejects non-remote (office/hybrid) offers with wrong or missing city BEFORE LLM; full-remote offers are kept.</div>`
        : `<div class="mode-hint mand">Mandatory: algorithm rejects mismatched or missing field values BEFORE sending to LLM.</div>`)
    : `<div class="mode-hint pref">Preference (${cfg.weight} pts): awards points when matched; if missing on offer, LLM decides points.</div>`;
  return {
    isMand,
    switchHtml: `
      <div class="mode-switch" data-criterion="${key}">
        <button type="button" class="mode-btn ${!isMand ? "active-pref" : ""}" data-mode="preference" data-key="${key}">Preference</button>
        <button type="button" class="mode-btn ${isMand ? "active-mand" : ""}" data-mode="mandatory" data-key="${key}">Mandatory</button>
      </div>`,
    hintHtml: hint,
    weightHtml: `
      <div class="weight-box">
        <span>Weight:</span>
        <input type="range" min="0" max="100" value="${cfg.weight}" data-weight-range="${key}">
        <input type="number" min="0" max="100" value="${cfg.weight}" data-weight-num="${key}" style="width:68px;">
        <span>pts</span>
      </div>`,
  };
}

function renderCoreCriteria() {
  const grid = document.getElementById("core-criteria-grid");
  grid.innerHTML = CORE_META.map(meta => {
    const cfg = ensureCriterion(meta.key);
    const { isMand, switchHtml, hintHtml, weightHtml } = renderModeSwitch(meta.key);
    let inputHtml = "";
    if (meta.kind === "textarea") {
      inputHtml = `<textarea data-profile-field="${meta.key}" placeholder="${escapeHtml(meta.placeholder)}">${escapeHtml(state.profile[meta.key] || "")}</textarea>`;
    } else if (meta.kind === "list") {
      const val = (state.profile.technologie || []).join(", ");
      const mm = cfg.match_mode || "any";
      const minMatch = cfg.min_match || 1;
      inputHtml = `
        <input type="text" data-profile-list="${meta.key}" value="${escapeHtml(val)}" placeholder="${escapeHtml(meta.placeholder)}">
        <div class="row">
          <label style="margin:0;">Tech match rule:</label>
          <select data-tech-match-mode style="width:auto;">
            <option value="any" ${mm === "any" ? "selected" : ""}>At least 1 listed tech</option>
            <option value="min" ${mm === "min" ? "selected" : ""}>At least N listed techs</option>
            <option value="all" ${mm === "all" ? "selected" : ""}>All listed techs</option>
          </select>
          <input type="number" min="1" max="20" value="${minMatch}" data-tech-min-match style="width:72px; ${mm === "min" ? "" : "display:none;"}">
        </div>`;
    } else if (meta.kind === "modes") {
      const picked = Array.isArray(state.profile[meta.key]) ? state.profile[meta.key] : [];
      inputHtml = `<div class="chips">${WORK_MODE_OPTIONS.map(m => `<label class="toggle-pill"><input type="checkbox" data-profile-mode="${meta.key}" value="${m.id}" ${picked.includes(m.id) ? "checked" : ""}> ${m.label}</label>`).join("")}</div>`;
    } else {
      inputHtml = `<input type="text" data-profile-field="${meta.key}" value="${escapeHtml(state.profile[meta.key] || "")}" placeholder="${escapeHtml(meta.placeholder)}">`;
    }
    return `
      <div class="card ${isMand ? "mandatory-card" : ""}" id="card-${meta.key}">
        <div class="card-head">
          <div>
            <h3 class="card-title">${escapeHtml(meta.title)}</h3>
          </div>
          ${switchHtml}
        </div>
        ${hintHtml}
        ${inputHtml}
        <div class="row">${weightHtml}</div>
      </div>`;
  }).join("");
  bindCriteriaEvents(grid);
}

function renderAdvancedFilters() {
  const sf = state.profile.search_filters || {};
  const grid = document.getElementById("advanced-filters-grid");

  const sen = renderModeSwitch("seniority");
  const con = renderModeSwitch("contract_types");
  const req = renderModeSwitch("required_keywords");
  const exc = renderModeSwitch("excluded_keywords");
  const cmp = renderModeSwitch("excluded_companies");

  const seniorityPills = SENIORITY_OPTIONS.map(lvl => {
    const checked = (sf.seniority || []).includes(lvl) ? "checked" : "";
    return `<label class="toggle-pill"><input type="checkbox" data-sf-check="seniority" value="${lvl}" ${checked}> ${lvl}</label>`;
  }).join("");

  const contractPills = CONTRACT_OPTIONS.map(c => {
    const checked = (sf.contract_types || []).includes(c.id) ? "checked" : "";
    return `<label class="toggle-pill"><input type="checkbox" data-sf-check="contract_types" value="${c.id}" ${checked}> ${c.label}</label>`;
  }).join("");

  grid.innerHTML = `
    <div class="card ${sen.isMand ? "mandatory-card" : ""}">
      <div class="card-head">
        <div><h3 class="card-title">Seniority Level Filter</h3><div class="card-sub">Explicit seniority levels to accept (optional).</div></div>
        ${sen.switchHtml}
      </div>
      ${sen.hintHtml}
      <div class="chips">${seniorityPills}</div>
      <div class="row">${sen.weightHtml}</div>
    </div>

    <div class="card ${con.isMand ? "mandatory-card" : ""}">
      <div class="card-head">
        <div><h3 class="card-title">Contract Types</h3><div class="card-sub">Explicit contract types (B2B, UoP, UZ, UoD).</div></div>
        ${con.switchHtml}
      </div>
      ${con.hintHtml}
      <div class="chips">${contractPills}</div>
      <div class="row">${con.weightHtml}</div>
    </div>

    <div class="card">
      <div class="card-head">
        <div><h3 class="card-title">Structured Minimum Salary Override (PLN / month)</h3><div class="card-sub">Optional exact numeric floor (0 = parse from wynagrodzenie text). Uses wynagrodzenie mode.</div></div>
      </div>
      <input type="number" min="0" step="500" id="sf-min-salary" value="${Number(sf.min_salary_pln || 0)}">
    </div>

    <div class="card ${req.isMand ? "mandatory-card" : ""}">
      <div class="card-head">
        <div><h3 class="card-title">Required Keywords</h3><div class="card-sub">Comma-separated keywords that must appear in the offer.</div></div>
        ${req.switchHtml}
      </div>
      ${req.hintHtml}
      <input type="text" data-sf-list="required_keywords" value="${escapeHtml((sf.required_keywords || []).join(", "))}" placeholder="e.g. mentoring, API">
      <div class="row">${req.weightHtml}</div>
    </div>

    <div class="card ${exc.isMand ? "mandatory-card" : ""}">
      <div class="card-head">
        <div><h3 class="card-title">Excluded Keywords (Instant Blocklist)</h3><div class="card-sub">Comma-separated deal-breaker terms rejected before LLM.</div></div>
        ${exc.switchHtml}
      </div>
      ${exc.hintHtml}
      <input type="text" data-sf-list="excluded_keywords" value="${escapeHtml((sf.excluded_keywords || []).join(", "))}" placeholder="e.g. PHP, COBOL, Senior, Sales">
      <div class="row">${exc.weightHtml}</div>
    </div>

    <div class="card ${cmp.isMand ? "mandatory-card" : ""}">
      <div class="card-head">
        <div><h3 class="card-title">Excluded Companies</h3><div class="card-sub">Comma-separated company names to skip automatically.</div></div>
        ${cmp.switchHtml}
      </div>
      ${cmp.hintHtml}
      <input type="text" data-sf-list="excluded_companies" value="${escapeHtml((sf.excluded_companies || []).join(", "))}" placeholder="e.g. SpamAgency, BodyShop Ltd">
      <div class="row">${cmp.weightHtml}</div>
    </div>
  `;
  bindCriteriaEvents(grid);

  const minSal = document.getElementById("sf-min-salary");
  if (minSal) {
    minSal.addEventListener("input", () => {
      state.profile.search_filters.min_salary_pln = Math.max(0, parseInt(minSal.value || "0", 10) || 0);
      setDirty(true);
    });
  }
  grid.querySelectorAll("[data-sf-check]").forEach(cb => {
    cb.addEventListener("change", () => {
      const key = cb.dataset.sfCheck;
      const vals = Array.from(grid.querySelectorAll(`[data-sf-check="${key}"]:checked`)).map(x => x.value);
      state.profile.search_filters[key] = vals;
      setDirty(true);
    });
  });
  grid.querySelectorAll("[data-sf-list]").forEach(inp => {
    inp.addEventListener("input", () => {
      const key = inp.dataset.sfList;
      state.profile.search_filters[key] = inp.value.split(",").map(s => s.trim()).filter(Boolean);
      setDirty(true);
    });
  });
}

function bindCriteriaEvents(container) {
  container.querySelectorAll("[data-mode]").forEach(btn => {
    btn.addEventListener("click", () => {
      const key = btn.dataset.key;
      ensureCriterion(key).mode = btn.dataset.mode;
      setDirty(true);
      renderCoreCriteria();
      renderAdvancedFilters();
    });
  });
  container.querySelectorAll("[data-weight-range]").forEach(rng => {
    rng.addEventListener("input", () => {
      const key = rng.dataset.weightRange;
      const val = Math.max(0, Math.min(100, parseInt(rng.value, 10) || 0));
      ensureCriterion(key).weight = val;
      const num = container.querySelector(`[data-weight-num="${key}"]`);
      if (num) num.value = val;
      setDirty(true);
    });
  });
  container.querySelectorAll("[data-weight-num]").forEach(num => {
    num.addEventListener("input", () => {
      const key = num.dataset.weightNum;
      const val = Math.max(0, Math.min(100, parseInt(num.value, 10) || 0));
      ensureCriterion(key).weight = val;
      const rng = container.querySelector(`[data-weight-range="${key}"]`);
      if (rng) rng.value = val;
      setDirty(true);
    });
  });
  container.querySelectorAll("[data-profile-field]").forEach(inp => {
    inp.addEventListener("input", () => {
      state.profile[inp.dataset.profileField] = inp.value;
      setDirty(true);
    });
  });
  container.querySelectorAll("[data-profile-list]").forEach(inp => {
    inp.addEventListener("input", () => {
      state.profile[inp.dataset.profileList] = inp.value.split(",").map(s => s.trim()).filter(Boolean);
      setDirty(true);
    });
  });
  container.querySelectorAll("[data-profile-mode]").forEach(cb => {
    cb.addEventListener("change", () => {
      const key = cb.dataset.profileMode;
      state.profile[key] = Array.from(container.querySelectorAll(`[data-profile-mode="${key}"]:checked`)).map(x => x.value);
      setDirty(true);
    });
  });
  const mmSel = container.querySelector("[data-tech-match-mode]");
  const mmInp = container.querySelector("[data-tech-min-match]");
  if (mmSel) {
    mmSel.addEventListener("change", () => {
      ensureCriterion("technologie").match_mode = mmSel.value;
      if (mmInp) mmInp.style.display = mmSel.value === "min" ? "" : "none";
      setDirty(true);
    });
  }
  if (mmInp) {
    mmInp.addEventListener("input", () => {
      ensureCriterion("technologie").min_match = Math.max(1, parseInt(mmInp.value || "1", 10) || 1);
      setDirty(true);
    });
  }
}

function renderSettingsAndWebsites() {
  document.getElementById("set-offers-to-scrape").value = state.settings.offers_to_scrape;
  document.getElementById("set-batch").value = state.settings.batch || 1;
  showBatchRange();
  document.getElementById("set-offers-in-report").value = state.settings.offers_in_report;
  document.getElementById("set-offers-in-list").value = state.settings.offers_in_list ?? "";
  document.getElementById("set-min-offers").value = state.settings.min_offers_for_report;
  document.getElementById("set-max-pages").value = state.settings.max_pages_per_board;
  document.getElementById("set-preselection-model").value = state.settings.llm.preselection_model;
  document.getElementById("set-analysis-model").value = state.settings.llm.analysis_model;
  document.getElementById("set-offer-cache-dir").value = state.settings.offer_cache_dir || "";
  const ci = state.offerCacheInfo;
  document.getElementById("offer-cache-hint").textContent = ci
    ? `Active DB (${ci.source}): ${ci.path} (${ci.active} active <= 60d)`
    : "";

  const list = document.getElementById("websites-list");
  list.innerHTML = state.websites.map((site, i) => `
    <span class="chip">${escapeHtml(site)} <button type="button" data-rm-site="${i}" title="Remove">&times;</button></span>
  `).join("");
  list.querySelectorAll("[data-rm-site]").forEach(btn => {
    btn.addEventListener("click", () => {
      state.websites.splice(parseInt(btn.dataset.rmSite, 10), 1);
      setDirty(true);
      renderSettingsAndWebsites();
    });
  });

  const qb = document.getElementById("quick-boards");
  qb.innerHTML = QUICK_BOARDS.map(b => {
    const exists = state.websites.includes(b);
    return `<button type="button" class="sm" data-quick-board="${b}" ${exists ? "disabled" : ""}>${exists ? "✓" : "+"} ${b}</button>`;
  }).join("");
  qb.querySelectorAll("[data-quick-board]").forEach(btn => {
    btn.addEventListener("click", () => {
      const b = btn.dataset.quickBoard;
      if (!state.websites.includes(b)) {
        state.websites.push(b);
        setDirty(true);
        renderSettingsAndWebsites();
      }
    });
  });
}

function updateDeletePresetState() {
  const name = document.getElementById("preset-select").value;
  const preset = state.presets[name];
  document.getElementById("btn-delete-preset").disabled = !(preset && preset.custom);
}

function renderPresets() {
  const sel = document.getElementById("preset-select");
  sel.innerHTML = Object.entries(state.presets).map(([name, info]) => {
    const tag = info.custom ? " [Custom]" : "";
    return `<option value="${escapeHtml(name)}">${escapeHtml(name + tag)}</option>`;
  }).join("");
  updateDeletePresetState();
}

function renderReports() {
  const list = document.getElementById("reports-list");
  if (!state.reports.length) {
    list.innerHTML = `<span style="color:var(--muted);font-size:0.86rem;">No reports found in FoundJobs/ yet. Run <code>job-finder</code> to generate one.</span>`;
    return;
  }
  list.innerHTML = state.reports.map(r =>
    `<button type="button" class="sm" data-report="${escapeHtml(r.name)}">${escapeHtml(r.name)} (${Math.round(r.size/1024)} KB)</button>`
  ).join("");
  list.querySelectorAll("[data-report]").forEach(btn => {
    btn.addEventListener("click", async () => {
      const res = await fetch("/api/reports/" + encodeURIComponent(btn.dataset.report));
      document.getElementById("report-viewer").textContent = res.ok ? await res.text() : "Failed to load report.";
    });
  });
}

function batchRange() {
  const n = state.settings.offers_to_scrape, b = state.settings.batch || 1;
  return b > 1 ? `${n} offers not given before (batch ${b})` : `the first ${n} offers`;
}

function showBatchRange() {
  document.getElementById("batch-range").textContent = batchRange();
}

function syncSettingsFromInputs() {
  state.settings.offers_to_scrape = parseInt(document.getElementById("set-offers-to-scrape").value, 10);
  const batch = parseInt(document.getElementById("set-batch").value, 10);
  if (batch > 1) state.settings.batch = batch; else delete state.settings.batch;
  showBatchRange();
  state.settings.offers_in_report = parseInt(document.getElementById("set-offers-in-report").value, 10);
  const listed = document.getElementById("set-offers-in-list").value.trim();
  if (listed) state.settings.offers_in_list = parseInt(listed, 10); else delete state.settings.offers_in_list;
  state.settings.min_offers_for_report = parseInt(document.getElementById("set-min-offers").value, 10);
  state.settings.max_pages_per_board = parseInt(document.getElementById("set-max-pages").value, 10);
  state.settings.llm.preselection_model = document.getElementById("set-preselection-model").value.trim();
  state.settings.llm.analysis_model = document.getElementById("set-analysis-model").value.trim();
  const cacheDir = document.getElementById("set-offer-cache-dir").value.trim();
  if (cacheDir) state.settings.offer_cache_dir = cacheDir; else delete state.settings.offer_cache_dir;
}

function profileLabel(name) {
  return name ? `${name} (user_profile_${name}.toml)` : "default (user_profile.toml)";
}

function renderProfile(data) {
  state.profiles = data.profiles || [""];
  const sel = document.getElementById("profile-select");
  sel.innerHTML = state.profiles.map(n => `<option value="${escapeHtml(n)}">${escapeHtml(profileLabel(n))}</option>`).join("");
  sel.value = state.profileName;
  document.getElementById("profile-run-hint").textContent = "job-finder --cli" + (state.profileName ? " --profile " + state.profileName : "");
  document.getElementById("profile-file-name").textContent = data.profile_file;
  document.getElementById("profile-file-text").textContent = data.profile_toml;
}

async function loadConfig() {
  clearBanner();
  let res = await fetch("/api/config?profile=" + encodeURIComponent(state.profileName));
  if (res.status === 404 && state.profileName) {   // e.g. its file was deleted: back to user_profile.toml
    showBanner(`Profile "${state.profileName}" not found, showing the default one.`, "err");
    state.profileName = "";
    res = await fetch("/api/config");
  }
  const data = await res.json();
  state.settings = data.settings;
  state.offerCacheInfo = data.offer_cache_info || null;
  state.websites = data.websites;
  state.profile = data.profile;
  state.presets = data.presets || {};
  state.reports = data.reports || [];
  document.getElementById("data-dir-pill").textContent = data.data_dir;
  setDirty(false);
  renderProfile(data);
  renderSearchInfo();
  renderCoreCriteria();
  renderAdvancedFilters();
  renderSettingsAndWebsites();
  renderPresets();
  renderReports();
  await runSimulation();
}

async function saveConfig() {
  clearBanner();
  syncSettingsFromInputs();
  const res = await fetch("/api/config", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      settings: state.settings,
      websites: state.websites,
      profile: state.profile,
      profile_name: state.profileName,
    }),
  });
  const data = await res.json();
  if (!res.ok) {
    showBanner("Validation error: " + (data.errors || [data.error]).join(" | "), "err");
    return false;
  }
  setDirty(false);
  state.offerCacheInfo = data.config.offer_cache_info || null;
  renderProfile(data.config);
  renderSettingsAndWebsites();
  showBanner(`Saved cleanly to YourData/settings.toml, websites.toml, and ${data.config.profile_file}!`, "ok");
  await runSimulation();
  return true;
}

let simItemsCache = [];
let simFilterMode = "all";

function renderSimTable() {
  const keptCount = simItemsCache.filter(x => x.accepted).length;
  const rejCount = simItemsCache.length - keptCount;
  document.getElementById("sim-filter-all").textContent = `All (${simItemsCache.length})`;
  document.getElementById("sim-filter-kept").textContent = `Kept (${keptCount})`;
  document.getElementById("sim-filter-rejected").textContent = `Rejected (${rejCount})`;
  ["all", "kept", "rejected"].forEach(m => {
    const b = document.getElementById("sim-filter-" + m);
    b.style.borderColor = simFilterMode === m ? "var(--accent)" : "";
    b.style.background = simFilterMode === m ? "var(--accent-soft)" : "";
  });

  const sorted = [...simItemsCache].sort((a, b) => {
    if (a.accepted !== b.accepted) return a.accepted ? -1 : 1;
    return (b.preference_points || 0) - (a.preference_points || 0);
  });
  const visible = sorted.filter(item =>
    simFilterMode === "all" ? true : (simFilterMode === "kept" ? item.accepted : !item.accepted)
  );
  const tbody = document.getElementById("sim-table-body");
  tbody.innerHTML = visible.map(item => {
    const badge = item.accepted
      ? `<span class="badge badge-keep">KEPT</span>`
      : `<span class="badge badge-rej">REJECTED</span>`;
    const details = item.accepted
      ? `<div>Pref score: <strong>${item.preference_points} / ${item.preference_max_scored} pts</strong></div>`
        + (item.deferred_to_llm.length ? `<div style="margin-top:4px;"><span class="badge badge-llm">Missing &rarr; LLM: ${escapeHtml(item.deferred_to_llm.join(", "))}</span></div>` : "")
      : `<div style="color:#fca5a5;">${item.rejection_reasons.map(escapeHtml).join("<br>")}</div>`;
    return `<tr>
      <td>${badge}</td>
      <td><strong>${escapeHtml(item.stanowisko)}</strong><div style="color:var(--muted);">${escapeHtml(item.firma)}</div></td>
      <td>
        <div>${escapeHtml((item.technologie || []).join(", ") || "—")}</div>
        <div style="color:var(--muted);font-size:0.8rem;">${escapeHtml(item.wynagrodzenie || "(no salary)")} · ${escapeHtml(item.lokalizacja || "(no city)")} · ${escapeHtml(item.tryb_pracy || "(no mode)")}</div>
      </td>
      <td>${details}</td>
    </tr>`;
  }).join("");
}

async function runSimulation() {
  const res = await fetch("/api/preview", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ profile: state.profile }),
  });
  if (!res.ok) return;
  const data = await res.json();
  const s = data.savings;
  document.getElementById("sim-stats").innerHTML = `
    <div class="stat"><div class="stat-val" style="color:var(--ok);">${s.sent_to_llm} / ${s.total_offers}</div><div class="stat-lbl">Offers sent to LLM</div></div>
    <div class="stat"><div class="stat-val" style="color:var(--mandatory);">${s.mandatory_rejected}</div><div class="stat-lbl">Rejected algorithmically (0 LLM tokens)</div></div>
    <div class="stat"><div class="stat-val">${s.baseline_est_tokens} &rarr; ${s.optimized_est_tokens}</div><div class="stat-lbl">Est. preselection tokens</div></div>
    <div class="stat"><div class="stat-val" style="color:var(--accent);">${s.savings_pct}%</div><div class="stat-lbl">Est. pre-LLM token savings</div></div>
  `;
  simItemsCache = data.items || [];
  renderSimTable();
}

function activateTab(name) {
  document.querySelectorAll(".tab").forEach(t => t.classList.toggle("active", t.dataset.tab === name));
  document.querySelectorAll(".panel").forEach(p => p.classList.toggle("active", p.id === "tab-" + name));
}

document.querySelectorAll(".tab").forEach(tab => {
  tab.addEventListener("click", () => {
    activateTab(tab.dataset.tab);
    if (tab.dataset.tab === "simulator") runSimulation();
    if (tab.dataset.tab === "search") renderSearchInfo();
  });
});

["set-offers-to-scrape","set-batch","set-offers-in-report","set-offers-in-list","set-min-offers","set-max-pages","set-preselection-model","set-analysis-model","set-offer-cache-dir"].forEach(id => {
  document.getElementById(id).addEventListener("input", () => { syncSettingsFromInputs(); setDirty(true); });
});

document.getElementById("btn-add-website").addEventListener("click", () => {
  const inp = document.getElementById("website-input");
  const val = inp.value.trim();
  if (!val) return;
  if (!state.websites.includes(val)) {
    state.websites.push(val);
    setDirty(true);
    renderSettingsAndWebsites();
  }
  inp.value = "";
});

document.getElementById("profile-select").addEventListener("change", e => {
  if (state.dirty && !confirm("Discard your unsaved changes and open another profile?")) {
    e.target.value = state.profileName;
    return;
  }
  state.profileName = e.target.value;
  loadConfig();
});

document.getElementById("btn-new-profile").addEventListener("click", async () => {
  const name = document.getElementById("new-profile-name").value.trim();
  if (!name) { showBanner("Enter a profile name first, e.g. cpp.", "err"); return; }
  if (state.dirty && !confirm("The new profile copies this one as saved on disk. Discard your unsaved changes?")) return;
  const res = await fetch("/api/profiles", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, copy_from: state.profileName }),
  });
  const data = await res.json();
  if (!res.ok) { showBanner((data.errors || [data.error]).join(" | "), "err"); return; }
  document.getElementById("new-profile-name").value = "";
  state.profileName = name;
  await loadConfig();
  showBanner(`Created YourData/user_profile_${name}.toml as a copy. Edit it and click Save Config.`, "ok");
});

document.getElementById("btn-save").addEventListener("click", saveConfig);
document.getElementById("btn-reload").addEventListener("click", loadConfig);
document.getElementById("btn-simulate").addEventListener("click", () => { activateTab("simulator"); runSimulation(); });
document.getElementById("btn-run-sim-2").addEventListener("click", runSimulation);
document.getElementById("preset-select").addEventListener("change", updateDeletePresetState);
document.getElementById("sim-filter-all").addEventListener("click", () => { simFilterMode = "all"; renderSimTable(); });
document.getElementById("sim-filter-kept").addEventListener("click", () => { simFilterMode = "kept"; renderSimTable(); });
document.getElementById("sim-filter-rejected").addEventListener("click", () => { simFilterMode = "rejected"; renderSimTable(); });

document.getElementById("btn-apply-preset").addEventListener("click", () => {
  const name = document.getElementById("preset-select").value;
  const preset = state.presets[name];
  if (!preset) return;
  if (preset.criteria) {
    state.profile.criteria = JSON.parse(JSON.stringify(preset.criteria));
  }
  if (preset.search_filters && Object.keys(preset.search_filters).length) {
    state.profile.search_filters = Object.assign({}, state.profile.search_filters, JSON.parse(JSON.stringify(preset.search_filters)));
  }
  setDirty(true);
  renderCoreCriteria();
  renderAdvancedFilters();
  runSimulation();
  showBanner(`Applied preset "${name}" — click Save Config to persist to disk.`, "ok");
});

document.getElementById("btn-save-preset").addEventListener("click", async () => {
  const name = document.getElementById("new-preset-name").value.trim();
  if (!name) { showBanner("Enter a preset name first.", "err"); return; }
  const res = await fetch("/api/presets", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name,
      criteria: state.profile.criteria,
      search_filters: state.profile.search_filters,
    }),
  });
  const data = await res.json();
  if (!res.ok) { showBanner((data.errors || [data.error]).join(" | "), "err"); return; }
  state.presets = data.presets;
  document.getElementById("new-preset-name").value = "";
  renderPresets();
  document.getElementById("preset-select").value = name;
  updateDeletePresetState();
  showBanner(`Saved custom preset "${name}".`, "ok");
});

document.getElementById("btn-delete-preset").addEventListener("click", async () => {
  const name = document.getElementById("preset-select").value;
  const res = await fetch("/api/presets/" + encodeURIComponent(name), { method: "DELETE" });
  const data = await res.json();
  if (!res.ok) { showBanner((data.errors || [data.error]).join(" | "), "err"); return; }
  state.presets = data.presets;
  renderPresets();
  showBanner(`Deleted custom preset "${name}".`, "ok");
});

let searchNext = 0, searchTimer = null, searchReport = null, searchList = null;
const SEARCH_STATES = { idle: "Not started yet", running: "Running…", stopping: "Stopping…", done: "Finished", failed: "Failed", stopped: "Stopped" };

function renderSearchInfo() {
  if (!state.settings) return;
  document.getElementById("search-what").textContent =
    `Profile: ${profileLabel(state.profileName)} · ${batchRange()} from ${state.websites.join(", ")} · ` +
    `best ${state.settings.offers_in_report} described in the report` +
    (state.settings.offers_in_list > state.settings.offers_in_report ? `, ${state.settings.offers_in_report + 1}-${state.settings.offers_in_list} listed without summary` : "") +
    ` · AI models: ${state.settings.llm.preselection_model} (preselection), ${state.settings.llm.analysis_model} (report)`;
}

function renderSearch(s, reset) {
  const log = document.getElementById("search-log");
  if (reset) log.innerHTML = "";
  log.insertAdjacentHTML("beforeend", s.lines.map(l =>
    `<div class="log-line lvl-${l.level.toLowerCase()}"><span class="log-time">${l.time}</span>` +
    `<span class="log-lvl">${l.level}</span><span>${escapeHtml(l.text)}</span></div>`).join(""));
  if (s.lines.length) log.scrollTop = log.scrollHeight;
  searchNext = s.next;
  const running = s.state === "running" || s.state === "stopping";
  document.getElementById("btn-start-search").disabled = running;
  document.getElementById("btn-stop-search").style.display = s.state === "running" ? "" : "none";
  document.getElementById("search-state").textContent = SEARCH_STATES[s.state] +
    (s.started ? ` (started ${s.started}${s.profile ? ", profile " + s.profile : ", default profile"})` : "");
  searchReport = s.state === "done" ? s.report : null;
  searchList = running ? null : s.list;   // saved before the summary step, so kept even if a later step failed
  document.getElementById("search-result").style.display = searchReport || searchList ? "flex" : "none";
  document.getElementById("search-report-name").textContent = searchReport ? "Report: FoundJobs/" + searchReport : "";
  ["btn-view-report", "btn-download-report"].forEach(id => document.getElementById(id).style.display = searchReport ? "" : "none");
  document.getElementById("search-list-name").textContent = searchList ? "List without summary: FoundJobs/" + searchList : "";
  ["btn-view-list", "btn-download-list"].forEach(id => document.getElementById(id).style.display = searchList ? "" : "none");
  return running;
}

async function pollSearch(reset) {
  clearTimeout(searchTimer);
  const s = await (await fetch("/api/search?since=" + (reset ? 0 : searchNext))).json();
  if (renderSearch(s, reset)) {
    searchTimer = setTimeout(() => pollSearch(false), 1000);
  } else if (s.state === "done" && !reset) {   // just finished: the Reports tab lists the new report too
    const data = await (await fetch("/api/config?profile=" + encodeURIComponent(state.profileName))).json();
    if (data.reports) { state.reports = data.reports; renderReports(); }
  }
}

async function startSearch() {
  if (state.dirty) {
    if (!confirm("You have unsaved changes, and the search uses the files as saved on disk. Save them first and continue?")) return;
    if (!await saveConfig()) return;
  }
  if (!confirm("Start an ONLINE search?\n\nIt scrapes the job boards on the internet and sends the offers to the AI " +
               "(LLM calls that use your AI plan or credits). It usually takes 5-30 minutes.")) return;
  const res = await fetch("/api/search", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ profile: state.profileName }),
  });
  const data = await res.json();
  if (!res.ok) { showBanner((data.errors || [data.error]).join(" | "), "err"); return; }
  document.getElementById("search-report").style.display = "none";
  renderSearch(data, true);
  searchTimer = setTimeout(() => pollSearch(false), 1000);
}

document.getElementById("btn-go-search").addEventListener("click", () => { renderSearchInfo(); activateTab("search"); });
document.getElementById("btn-start-search").addEventListener("click", startSearch);
document.getElementById("btn-stop-search").addEventListener("click", async () => {
  if (!confirm("Stop the search? Nothing is saved for this run.")) return;
  await fetch("/api/search/stop", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
  pollSearch(false);
});
async function viewFile(name) {
  const res = await fetch("/api/reports/" + encodeURIComponent(name));
  const pre = document.getElementById("search-report");
  pre.textContent = res.ok ? await res.text() : "Failed to load " + name + ".";
  pre.style.display = "";
  pre.scrollIntoView({ behavior: "smooth" });
}
function downloadFile(name) {
  const a = document.createElement("a");
  a.href = "/api/reports/" + encodeURIComponent(name);
  a.download = name;
  a.click();
}
document.getElementById("btn-view-report").addEventListener("click", () => viewFile(searchReport));
document.getElementById("btn-download-report").addEventListener("click", () => downloadFile(searchReport));
document.getElementById("btn-view-list").addEventListener("click", () => viewFile(searchList));
document.getElementById("btn-download-list").addEventListener("click", () => downloadFile(searchList));

loadConfig().then(() => pollSearch(true));
</script>
</body>
</html>
"""


def _json_response(status: int, data) -> tuple[int, str, bytes]:
    raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
    return int(status), "application/json; charset=utf-8", raw


def _parse_json_body(body: bytes):
    if len(body) > MAX_BODY_BYTES:
        return None, "request body too large"
    if not body:
        return {}, None
    try:
        return json.loads(body.decode("utf-8")), None
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        return None, f"invalid JSON: {e}"


def dispatch_request(method: str, raw_path: str, body: bytes = b"") -> tuple[int, str, bytes]:
    """Pure in-process HTTP router used by JobFinderHandler (and testable without sockets)."""
    path = urlsplit(raw_path).path
    method = method.upper()

    if method == "GET":
        if path in ("/", "/index.html"):
            return int(HTTPStatus.OK), "text/html; charset=utf-8", HTML_PAGE.encode("utf-8")
        if path == "/api/health":
            return _json_response(HTTPStatus.OK, {"ok": True})
        if path == "/api/config":
            profile_name = (parse_qs(urlsplit(raw_path).query).get("profile") or [""])[0]
            try:
                payload = config_store.load_all_config(profile_name)
                from evaluated_cache import cache_stats  # noqa: PLC0415

                payload["offer_cache_info"] = cache_stats(configured_dir=payload["settings"].get("offer_cache_dir") or "")
                return _json_response(HTTPStatus.OK, payload)
            except FileNotFoundError as e:
                return _json_response(HTTPStatus.NOT_FOUND, {"error": str(e)})
            except Exception as e:
                return _json_response(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(e)})
        if path == "/api/search":   # the online search's state and its lines from ?since=N on
            since = (parse_qs(urlsplit(raw_path).query).get("since") or ["0"])[0]
            return _json_response(HTTPStatus.OK, search_runner.status(int(since) if since.isdigit() else 0))
        if path.startswith("/api/reports/"):
            name = unquote(path.removeprefix("/api/reports/"))
            content = config_store.read_report(name)
            if content is None:
                return _json_response(HTTPStatus.NOT_FOUND, {"error": "report not found"})
            return int(HTTPStatus.OK), "text/plain; charset=utf-8", content.encode("utf-8")
        return _json_response(HTTPStatus.NOT_FOUND, {"error": "not found"})

    if method == "PUT":
        if path == "/api/config":
            payload, err = _parse_json_body(body)
            if err:
                return _json_response(HTTPStatus.BAD_REQUEST, {"errors": [err]})
            errors = config_store.save_all_config(payload)
            if errors:
                return _json_response(HTTPStatus.BAD_REQUEST, {"errors": errors})
            _reload_configuration_module()
            config = config_store.load_all_config(payload.get("profile_name") or "")
            from evaluated_cache import cache_stats  # noqa: PLC0415

            config["offer_cache_info"] = cache_stats(configured_dir=config["settings"].get("offer_cache_dir") or "")
            return _json_response(HTTPStatus.OK, {"ok": True, "config": config})
        return _json_response(HTTPStatus.NOT_FOUND, {"error": "not found"})

    if method == "POST":
        if path == "/api/preview":
            payload, err = _parse_json_body(body)
            if err or not isinstance(payload, dict):
                return _json_response(HTTPStatus.BAD_REQUEST, {"errors": [err or "invalid payload"]})
            profile = payload.get("profile") or config_store.load_all_config()["profile"]
            offers = payload.get("offers") if isinstance(payload.get("offers"), list) else _sample_offers()
            report = filter_offers(offers, profile)
            savings = estimate_pipeline_savings(offers, profile, report=report)
            items = [
                {
                    "stanowisko": ev.offer.get("stanowisko", ""),
                    "firma": ev.offer.get("firma", ""),
                    "technologie": ev.offer.get("technologie", []),
                    "wynagrodzenie": ev.offer.get("wynagrodzenie", ""),
                    "lokalizacja": ev.offer.get("lokalizacja", ""),
                    "tryb_pracy": ev.offer.get("tryb_pracy", ""),
                    "accepted": ev.accepted,
                    "rejection_reasons": ev.rejection_reasons,
                    "preference_points": ev.preference_points,
                    "preference_max_scored": ev.preference_max_scored,
                    "deferred_to_llm": ev.deferred_to_llm,
                }
                for ev in report.evaluations
            ]
            return _json_response(HTTPStatus.OK, {"savings": savings, "items": items})
        if path in ("/api/search", "/api/search/stop"):
            payload, err = _parse_json_body(body)
            if err or not isinstance(payload, dict):
                return _json_response(HTTPStatus.BAD_REQUEST, {"errors": [err or "invalid payload"]})
            if path == "/api/search/stop":
                errors = search_runner.stop()
            else:
                name = str(payload.get("profile") or "")
                prof_path = config_store.profile_path(name)
                if prof_path is None or not prof_path.is_file():
                    return _json_response(HTTPStatus.BAD_REQUEST, {"errors": [f"no profile called {name!r}"]})
                errors = search_runner.start(name)
            if errors:
                return _json_response(HTTPStatus.CONFLICT, {"errors": errors})
            return _json_response(HTTPStatus.OK, search_runner.status())
        if path == "/api/profiles":
            payload, err = _parse_json_body(body)
            if err or not isinstance(payload, dict):
                return _json_response(HTTPStatus.BAD_REQUEST, {"errors": [err or "invalid payload"]})
            errors = config_store.create_profile(str(payload.get("name") or ""), str(payload.get("copy_from") or ""))
            if errors:
                return _json_response(HTTPStatus.BAD_REQUEST, {"errors": errors})
            return _json_response(HTTPStatus.OK, {"ok": True, "profiles": config_store.list_profiles()})
        if path == "/api/presets":
            payload, err = _parse_json_body(body)
            if err or not isinstance(payload, dict):
                return _json_response(HTTPStatus.BAD_REQUEST, {"errors": [err or "invalid payload"]})
            errors = config_store.save_preset(payload.get("name", ""), payload)
            if errors:
                return _json_response(HTTPStatus.BAD_REQUEST, {"errors": errors})
            return _json_response(HTTPStatus.OK, {"ok": True, "presets": config_store.load_presets()})
        return _json_response(HTTPStatus.NOT_FOUND, {"error": "not found"})

    if method == "DELETE":
        if path.startswith("/api/presets/"):
            name = unquote(path.removeprefix("/api/presets/"))
            errors = config_store.delete_preset(name)
            if errors:
                return _json_response(HTTPStatus.BAD_REQUEST, {"errors": errors})
            return _json_response(HTTPStatus.OK, {"ok": True, "presets": config_store.load_presets()})
        return _json_response(HTTPStatus.NOT_FOUND, {"error": "not found"})

    return _json_response(HTTPStatus.METHOD_NOT_ALLOWED, {"error": "method not allowed"})


_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _validate_local_request(method: str, headers, content_length: int = 0) -> tuple[int, str] | None:
    """Reject cross-origin / DNS-rebinding requests against the localhost server."""
    host_header = (headers.get("Host") or "").strip() if headers else ""
    if host_header:
        host_name = (urlsplit(f"http://{host_header}").hostname or "").lower()
        if host_name and host_name not in _LOCAL_HOSTS:
            return int(HTTPStatus.FORBIDDEN), f"forbidden Host header: {host_header}"
    if method in ("PUT", "POST", "DELETE"):
        origin = (headers.get("Origin") or "").strip() if headers else ""
        if origin:
            origin_host = (urlsplit(origin).hostname or "").lower()
            if origin_host not in _LOCAL_HOSTS:
                return int(HTTPStatus.FORBIDDEN), f"forbidden cross-origin request: {origin}"
        ctype = (headers.get("Content-Type") or "").strip().lower() if headers else ""
        if content_length > 0 and ctype and not ctype.startswith("application/json"):
            return int(HTTPStatus.UNSUPPORTED_MEDIA_TYPE), "Content-Type must be application/json"
    return None


class JobFinderHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002
        pass

    def _handle(self, method: str) -> None:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            status, ctype, raw = _json_response(HTTPStatus.BAD_REQUEST, {"errors": ["invalid Content-Length"]})
        else:
            if length < 0 or length > MAX_BODY_BYTES:
                status, ctype, raw = _json_response(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"errors": ["request body too large"]})
            elif rejected := _validate_local_request(method, self.headers, length):
                code, msg = rejected
                status, ctype, raw = _json_response(code, {"errors": [msg]})
            else:
                body = self.rfile.read(length) if length else b""
                status, ctype, raw = dispatch_request(method, self.path, body)
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):  # noqa: N802
        self._handle("GET")

    def do_PUT(self):  # noqa: N802
        self._handle("PUT")

    def do_POST(self):  # noqa: N802
        self._handle("POST")

    def do_DELETE(self):  # noqa: N802
        self._handle("DELETE")


def create_server(host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    config_store.ensure_your_data()
    return ThreadingHTTPServer((host, port), JobFinderHandler)


def serve(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True) -> int:
    server = create_server(host, port)
    actual_port = server.server_address[1]
    url = f"http://{host}:{actual_port}"
    print(f"[INFO] JobFinder Config UI running at {url} (Ctrl+C to stop)")
    print(f"[INFO] Editing configs in: {config_store.your_data_dir()}")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="job-finder-web", description="Localhost config & 2-mode filter UI for JobFinder.")
    parser.add_argument("--host", default="127.0.0.1", help="bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="bind port (default: 8765)")
    parser.add_argument("--no-browser", action="store_true", help="do not auto-open the browser")
    args = parser.parse_args(argv)
    return serve(host=args.host, port=args.port, open_browser=not args.no_browser)


if __name__ == "__main__":
    raise SystemExit(main())
