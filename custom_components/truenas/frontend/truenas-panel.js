// TrueNAS panel for Home Assistant.
// Everything shown comes from the truenas/subscribe feed, so new, renamed and
// removed apps, datasets and tasks appear on their own. No external imports.

const TABS = [
  ["overview", "Overview", "mdi:view-dashboard"],
  ["storage", "Storage", "mdi:database"],
  ["apps", "Apps", "mdi:apps"],
  ["tasks", "Tasks", "mdi:sync"],
  ["system", "System", "mdi:nas"],
];

// Pages inside a tab
const SUBS = {
  storage: [["pools", "Pools"], ["datasets", "Datasets"], ["disks", "Disks"], ["shares", "Shares"]],
  system: [["host", "Host"], ["services", "Services"], ["vms", "VMs"]],
  tasks: [["cron", "Cron"], ["cloud", "Cloud"], ["rsync", "Rsync"], ["replication", "Replication"], ["snapshots", "Snapshots"]],
};

// What each page of the Tasks tab lists
const TASKS = {
  cron: { kind: "cronjob", type: "Cron job", title: (t) => t.name },
  cloud: { kind: "cloudsync", type: "Cloud sync", title: (t) => t.description, abort: true },
  rsync: { kind: "rsynctask", type: "Rsync", title: (t) => t.name, abort: true },
  replication: { kind: "replication", type: "Replication", title: (t) => t.name },
  snapshots: { kind: "snapshottask", type: "Snapshot task", title: (t) => t.dataset },
};
const failed = (t) => ["FAILED", "ERROR"].includes(t.state);

const NOTIFY_LABELS = {
  pool: "Pools (unhealthy or filling up)", disks: "Disks (health and temperature)", tasks: "Failed tasks",
  apps: "Crashed apps", services: "Stopped services", alerts: "TrueNAS alerts",
  offline: "TrueNAS unreachable", updates: "Updates available",
};
const STATS_EVERY = 10000;

// After this long without a touch the panel goes back to Overview
const IDLE_AFTER = 5 * 60 * 1000;
const IDLE_CHECK = 15000;
const ACTIVE_KEY = "truenas.lastActive";
const HOME_SUB = { storage: "pools", system: "host" };
// Our part of history.state; everything else in it is Home Assistant's
const NAV = "truenasNav";
// Not "scroll": live refreshes can cause that without anyone there
const INPUTS = ["pointerdown", "pointermove", "keydown", "wheel", "touchmove"];

// From this width, lists are tables instead of cards
const WIDE = "(min-width: 1000px)";

const RANGES = {
  "24h": { hours: 24, period: "5minute" },
  "7d": { hours: 168, period: "hour" },
  "30d": { hours: 720, period: "hour" },
  "1y": { hours: 8760, period: "day" },
};

const SERIES_COLORS = ["#2a78d6", "#eb6834"];
const HUES = ["#2a78d6", "#1baf7a", "#eda100", "#008300", "#4a3aa7", "#e34948", "#e87ba4", "#eb6834"];
const CHART_TTL = 5 * 60 * 1000;

const esc = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]
  );

const bytes = (value) => {
  let n = Number(value);
  if (!Number.isFinite(n)) return "—";
  const units = ["B", "KiB", "MiB", "GiB", "TiB", "PiB"];
  let i = 0;
  while (Math.abs(n) >= 1024 && i < units.length - 1) {
    n /= 1024;
    i += 1;
  }
  return `${n.toFixed(n >= 100 || i === 0 ? 0 : 1)} ${units[i]}`;
};

const num = (value, digits = 1) => {
  const n = Number(value);
  return Number.isFinite(n) ? n.toLocaleString(undefined, { maximumFractionDigits: digits }) : "—";
};

const when = (iso) => {
  const d = new Date(iso);
  if (!iso || Number.isNaN(d.getTime())) return "never";
  return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
};

const since = (iso) => {
  const ms = Date.now() - new Date(iso).getTime();
  if (!iso || !Number.isFinite(ms)) return "—";
  const days = Math.floor(ms / 86400000);
  const hours = Math.floor((ms % 86400000) / 3600000);
  return days ? `${days}d ${hours}h` : `${hours}h ${Math.floor((ms % 3600000) / 60000)}m`;
};

const STYLE = `
:host { display:block; height:100%; overflow:auto; background:var(--primary-background-color);
  color:var(--primary-text-color); font-family:var(--ha-font-family-body, Roboto, sans-serif); }
* { box-sizing:border-box; }
header { position:sticky; top:0; z-index:2; background:var(--app-header-background-color, var(--primary-color));
  color:var(--app-header-text-color, #fff); }
.bar { display:flex; align-items:center; gap:8px; min-height:56px; padding:0 12px; }
.bar h1 { font-size:20px; font-weight:500; margin:0; flex:1; }
select, input { font:inherit; color:var(--primary-text-color); background:var(--card-background-color);
  border:1px solid var(--divider-color); border-radius:8px; padding:8px 10px; min-height:40px; }
nav { display:flex; overflow-x:auto; scrollbar-width:none; }
nav button { flex:1 0 auto; background:none; border:0; border-bottom:3px solid transparent; color:inherit;
  opacity:.75; padding:10px 14px; min-height:44px; font:inherit; cursor:pointer; display:flex; gap:6px;
  align-items:center; justify-content:center; }
nav button[hidden] { display:none; }
nav button[aria-selected="true"] { opacity:1; border-bottom-color:currentColor; }
main { padding:12px; max-width:1400px; margin:0 auto; padding-bottom:calc(32px + env(safe-area-inset-bottom)); }
h2 { font-size:16px; font-weight:500; margin:20px 4px 8px; }
.grid { display:grid; gap:12px; grid-template-columns:repeat(auto-fill, minmax(min(300px, 100%), 1fr)); }
.tiles { display:grid; gap:8px; grid-template-columns:repeat(auto-fill, minmax(140px, 1fr)); }
.card { background:var(--card-background-color); border-radius:var(--ha-card-border-radius, 12px);
  border:1px solid var(--divider-color); padding:14px; min-width:0; }
.label { color:var(--secondary-text-color); font-size:13px; }
.big { font-size:24px; margin-top:4px; overflow-wrap:anywhere; }
.row { display:flex; align-items:center; gap:10px; }
.row .grow { flex:1; min-width:0; }
 .logo { position:relative; flex:none; width:40px; height:40px; border-radius:8px; overflow:hidden; display:flex;
  align-items:center; justify-content:center; background:var(--divider-color); font-size:18px; }
.logo img { position:absolute; inset:0; width:100%; height:100%; object-fit:contain; background:var(--card-background-color); }
.name { font-weight:500; overflow-wrap:anywhere; }
.actions { display:flex; flex-wrap:wrap; gap:8px; margin-top:10px; align-items:center; }
button.act { font:inherit; cursor:pointer; min-height:40px; padding:6px 14px; border-radius:20px;
  border:1px solid var(--divider-color); background:none; color:var(--primary-color); }
button.act.danger { color:var(--error-color); }
button.act.solid { background:var(--primary-color); color:var(--text-primary-color, #fff); border-color:transparent; }
button.act.solid.danger { background:var(--error-color); }
button.act:disabled { opacity:.45; cursor:default; }
button.link { background:none; border:0; padding:0; font:inherit; color:inherit; text-align:left; cursor:pointer; }
.pill { display:inline-block; font-size:12px; border-radius:12px; padding:3px 10px; border:1px solid currentColor; white-space:nowrap; }
.good { color:var(--success-color, #2e7d32); } .warn { color:var(--warning-color, #b26a00); }
.bad { color:var(--error-color); } .idle { color:var(--secondary-text-color); }
.meter { height:8px; border-radius:4px; background:var(--divider-color); overflow:hidden; margin:8px 0 4px; }
.meter i { display:block; height:100%; border-radius:4px; background:var(--primary-color); }
.meter i.warn { background:var(--warning-color, #b26a00); } .meter i.bad { background:var(--error-color); }
.banner { border-left:4px solid var(--warning-color, #b26a00); margin-bottom:8px; overflow-wrap:anywhere; }
.banner.bad { border-left-color:var(--error-color); color:inherit; }
.banner.good { border-left-color:var(--success-color, #2e7d32); color:inherit; }
button.problem, button.stat { display:block; width:100%; font:inherit; color:inherit; text-align:left; cursor:pointer; }
button.problem { border-left:4px solid var(--warning-color, #b26a00); }
button.problem.bad { border-left-color:var(--error-color); }
.stats { margin-top:12px; }
.card.update { border:2px solid var(--warning-color, #b26a00); }
.card.banner.update { border-left-width:4px; margin-bottom:12px; }
.grid.wide { grid-template-columns:repeat(auto-fill, minmax(min(560px, 100%), 1fr)); }
.sankey svg { display:block; margin-top:10px; height:auto; }
.sankey text { font-size:12px; fill:var(--primary-text-color); }
.sankey text.size { font-size:11px; fill:var(--secondary-text-color); }
.sankey [data-focus]:not(button) { cursor:pointer; }
.banner.info { border-left-color:var(--primary-color); }
.folder { grid-column:1 / -1; min-width:0; }
.folder > .card, .folder > .grid { margin-top:8px; }
.folder .card { box-shadow:none; border:1px solid var(--divider-color); }
details summary { cursor:pointer; min-height:32px; font-weight:500; line-height:32px; }
.item { border-top:1px solid var(--divider-color); padding:8px 0; }
.label a { color:var(--primary-color); }
.actions a { color:var(--primary-color); }
.banner a { color:var(--primary-color); }
.toolbar { display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin-bottom:12px; }
.toolbar input { flex:1; min-width:160px; }
.seg { display:inline-flex; border:1px solid var(--divider-color); border-radius:20px; overflow:hidden; }
.seg button { font:inherit; border:0; background:none; color:inherit; padding:6px 14px; min-height:36px; cursor:pointer; }
.seg button[aria-pressed="true"] { background:var(--primary-color); color:var(--text-primary-color, #fff); }
.chart { position:relative; touch-action:pan-y; }
.chart svg { width:100%; height:120px; display:block; overflow:visible; }
.chart .axis { display:flex; justify-content:space-between; font-size:11px; color:var(--secondary-text-color); }
.chart .readout { font-size:13px; min-height:18px; margin:4px 0; }
.chart .cross { position:absolute; top:0; width:1px; background:var(--secondary-text-color); pointer-events:none; }
.key { display:inline-block; width:10px; height:10px; border-radius:2px; margin:0 4px 0 8px; }
.empty { color:var(--secondary-text-color); text-align:center; padding:24px; }
dialog { border:0; border-radius:16px; padding:20px; width:min(560px, calc(100vw - 24px));
  max-height:85vh; overflow-y:auto; box-sizing:border-box;
  background:var(--card-background-color); color:var(--primary-text-color); }
dialog::backdrop { background:rgba(0,0,0,.5); }
dialog h3 { margin:0 0 10px; font-size:18px; }
dialog input { width:100%; margin-top:8px; }
dialog .actions { justify-content:flex-end; }
.subnav { display:flex; margin-bottom:12px; }
.subnav .seg button { min-width:88px; }
.tablewrap { overflow-x:auto; padding:0; }
table { border-collapse:collapse; width:100%; font-size:14px; }
th, td { text-align:left; padding:8px 12px; border-top:1px solid var(--divider-color); vertical-align:middle; }
th { border-top:0; font-weight:500; font-size:12px; color:var(--secondary-text-color); white-space:nowrap; }
td.num, th.num { text-align:right; white-space:nowrap; }
td .actions { margin-top:0; flex-wrap:nowrap; justify-content:flex-end; }
td button.act { min-height:34px; padding:4px 12px; white-space:nowrap; }
tr.update td:first-child { box-shadow:inset 3px 0 var(--warning-color, #b26a00); }
td .meter { width:140px; margin:0 0 4px; }
.fact { font-size:13px; align-items:baseline; }
.fact span:last-child { text-align:right; }
.dot { display:inline-block; width:7px; height:7px; border-radius:50%; margin-left:4px; vertical-align:super;
  background:var(--error-color, #db4437); box-shadow:0 0 0 1px #fff; }
.applink { display:flex; align-items:center; gap:12px; background:none; border:0; padding:0; color:inherit; font:inherit;
  text-align:left; cursor:pointer; min-width:0; min-height:40px; }
.applink:hover .name { text-decoration:underline; }
.detail a { color:var(--primary-color); }
.detail + .actions { position:sticky; bottom:-20px; margin:8px -20px -20px; padding:10px 20px;
  background:var(--card-background-color); border-top:1px solid var(--divider-color); }
.form .field { display:block; margin:10px 0; }
.form input[type=number], .form input[type=url] { min-height:40px; border-radius:8px; border:1px solid var(--divider-color);
  padding:0 8px; background:var(--card-background-color); color:var(--primary-text-color); font-size:14px; }
.form input[type=number] { width:90px; }
.form input[type=url] { width:100%; box-sizing:border-box; }
.form label.check { display:flex; align-items:center; gap:10px; min-height:34px; overflow-wrap:anywhere; }
.form .checks { max-height:220px; overflow-y:auto; border:1px solid var(--divider-color); border-radius:8px; padding:4px 10px; }
.form h2 { margin-top:0; }
.savebar { display:flex; gap:12px; align-items:center; margin:12px 0; }
pre.log { white-space:pre-wrap; overflow-wrap:anywhere; font-size:12px; background:rgba(127,127,127,.12);
  border-radius:8px; padding:8px; max-height:50vh; overflow-y:auto; margin:8px 0; }
.link { background:none; border:0; padding:0; font:inherit; color:var(--primary-color); text-decoration:underline; cursor:pointer; }
.detail h4 { margin:16px 0 6px; font-size:14px; }
.detail .item { border-top:1px solid var(--divider-color); padding:6px 0; overflow-wrap:anywhere; }
.detail .item .act { margin-top:6px; }
.detail .pre { white-space:pre-wrap; overflow-wrap:anywhere; font-size:13px; }
.indent { display:inline-block; width:22px; flex:none; }
.twisty { background:none; border:0; color:inherit; font:inherit; cursor:pointer; width:22px; flex:none; padding:0; }
.gear { background:none; border:0; color:inherit; cursor:pointer; min-width:40px; min-height:40px; border-radius:20px; }
.gear[aria-pressed="true"] { background:rgba(255,255,255,.2); }
.gear[hidden] { display:none; }
.back { background:none; border:0; color:inherit; cursor:pointer; width:48px; height:48px; border-radius:50%;
  display:flex; align-items:center; justify-content:center; flex:none; padding:0; }
.back[hidden], ha-menu-button[hidden] { display:none; }
@media (max-width: 700px) {
  nav { position:fixed; left:0; right:0; bottom:0; z-index:2; padding-bottom:env(safe-area-inset-bottom);
    background:var(--app-header-background-color, var(--primary-color)); }
  nav button { flex:1 1 0; flex-direction:column; gap:2px; padding:6px 2px; font-size:12px; min-height:56px;
    border-bottom:0; border-top:3px solid transparent; }
  nav button[aria-selected="true"] { border-top-color:currentColor; }
  main { padding-bottom:calc(88px + env(safe-area-inset-bottom)); }
  .subnav .seg { display:flex; width:100%; }
  .seg button { min-height:40px; }
  .subnav .seg button { flex:1; min-width:0; }
  .subnav .seg.many button { flex:auto; font-size:13px; padding:0 3px; }
  .toast { bottom:calc(72px + env(safe-area-inset-bottom)) !important; }
}
.toast { position:fixed; left:12px; right:12px; bottom:calc(12px + env(safe-area-inset-bottom)); margin:auto;
  max-width:520px; background:var(--primary-text-color); color:var(--primary-background-color);
  border-radius:8px; padding:12px 16px; z-index:3; }
`;

class TrueNASPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._data = null;
    this._error = "";
    this._tab = "overview";
    this._sub = { ...HOME_SUB };
    this._depth = 0; // in-panel history steps behind this one
    this._dialogs = []; // one entry per history step inside the dialog
    if (!this._idle()) this._restore();
    this._limits = { pool_warn: 80, pool_critical: 90, disk_temp: 0, ignored_apps: [] };
    this._stats = {};
    this._media = window.matchMedia(WIDE);
    this._resized = () => this._render();
    this._range = localStorage.getItem("truenas.range") || "24h";
    this._selected = null;
    this._search = "";
    this._busy = new Set();
    this._open = new Set();
    this._focus = new Map();
    this._charts = new Map();
    this._unsub = null;
    this._connection = null;
    this._popped = () => this._onPopState();
    this._active = () => this._touch();
    this._shown = () => {
      if (!document.hidden) this._checkIdle();
    };
  }

  set hass(hass) {
    this._hass = hass;
    this._syncMenu();
    if (hass.connection !== this._connection) this._subscribe();
  }

  get hass() {
    return this._hass;
  }

  set narrow(narrow) {
    this._narrow = narrow;
    this._syncMenu();
  }

  connectedCallback() {
    this._path = location.pathname.split("/")[1];
    this._build();
    this._media.addEventListener("change", this._resized);
    window.addEventListener("popstate", this._popped);
    document.addEventListener("visibilitychange", this._shown);
    for (const type of INPUTS) {
      this.addEventListener(type, this._active, { passive: true });
    }
    this._enter();
    this._subscribe();
    this._poll = setInterval(() => this._loadStats(), STATS_EVERY);
    this._idleTimer = setInterval(() => this._checkIdle(), IDLE_CHECK);
  }

  disconnectedCallback() {
    window.removeEventListener("popstate", this._popped);
    document.removeEventListener("visibilitychange", this._shown);
    for (const type of INPUTS) {
      this.removeEventListener(type, this._active);
    }
    clearInterval(this._idleTimer);
    // Forget the dialog first, so closing it doesn't move history on the way out
    this._dialogs = [];
    this._dialog?.close();
    this._unsubscribe();
    this._media.removeEventListener("change", this._resized);
    clearInterval(this._poll);
    clearTimeout(this._toastTimer);
  }

  // ------------------------------------------------------------------ data

  async _subscribe() {
    if (!this._hass || !this.isConnected) return;
    if (this._connection === this._hass.connection) return;
    this._unsubscribe();
    const connection = this._hass.connection;
    this._connection = connection;
    try {
      const unsub = await connection.subscribeMessage(
        (snapshot) => {
          this._data = snapshot;
          this._error = "";
          this._render();
        },
        { type: "truenas/subscribe" }
      );
      // The panel may have closed while subscribing
      if (this._connection === connection) this._unsub = unsub;
      else unsub();
    } catch (err) {
      this._connection = null;
      this._error = `Couldn't load TrueNAS: ${err?.message || err}`;
      this._render();
    }
  }

  _unsubscribe() {
    if (this._unsub) Promise.resolve(this._unsub()).catch(() => {});
    this._unsub = null;
    this._connection = null;
  }

  get _inst() {
    const all = this._data?.instances || [];
    return all.find((i) => i.entry_id === this._selected) || all[0];
  }

  // ------------------------------------------------------------ navigation

  // What history remembers: the tab, the page inside it and the pool drilled into
  _view() {
    return { tab: this._tab, sub: { ...this._sub }, focus: Object.fromEntries(this._focus) };
  }

  _viewKey() {
    const pools = this._tab === "storage" && this._sub.storage === "pools";
    return JSON.stringify([this._tab, this._sub[this._tab], pools ? [...this._focus] : []]);
  }

  _setView({ tab, sub, focus }) {
    if (tab !== this._tab) this._search = "";
    this._tab = tab;
    this._sub = { ...sub };
    this._focus = new Map(Object.entries(focus || {}));
    this._save();
  }

  get _isHome() {
    const drilled = this._tab === "storage" && this._sub.storage === "pools" && this._focus.size;
    return this._tab === "overview" && !drilled;
  }

  _history(method) {
    const state = { ...(history.state || {}), [NAV]: { depth: this._depth, dialog: this._dialogs.length, view: this._view() } };
    history[method](state, "");
  }

  // Run a change of view, and make it a step that back can undo
  _navigate(change) {
    const before = this._viewKey();
    change();
    this._render();
    if (this._viewKey() === before) return false;
    this._depth += 1;
    this._history("pushState");
    return true;
  }

  // The panel opened: take up the history entry it was opened on
  _enter() {
    const nav = history.state?.[NAV];
    const idle = this._idle();
    this._depth = nav?.depth || 0;
    if (idle) this._reset();
    else if (nav) this._setView(nav.view);
    this._touch(true);
    // An entry left by a dialog that is gone
    if (nav?.dialog > this._dialogs.length) {
      this._goHome = idle;
      history.go(this._dialogs.length - nav.dialog);
    } else this._history("replaceState");
    this._render();
  }

  _onPopState() {
    // Leaving for another Home Assistant page is its business
    if (location.pathname.split("/")[1] !== this._path) return;
    const nav = history.state?.[NAV];
    if (!nav) return;
    this._depth = nav.depth;
    if (nav.dialog > this._dialogs.length) {
      history.go(this._dialogs.length - nav.dialog);
      return;
    }
    const redraw = nav.dialog > 0 && nav.dialog < this._dialogs.length;
    this._dialogs.length = nav.dialog;
    if (!nav.dialog) {
      this._fetching = null;
      this._dialog.close();
    } else if (redraw) {
      this._dialogs.at(-1).draw();
    }
    if (this._goHome) {
      this._goHome = false;
      this._reset();
      this._history("replaceState");
      this._render();
      this.scrollTop = 0;
      return;
    }
    const before = this._viewKey();
    this._setView(nav.view);
    if (this._viewKey() === before) return;
    this._render();
    this.scrollTop = 0;
  }

  _back() {
    if (this._depth > 0) {
      history.back();
      return;
    }
    // Opened straight onto a page: back means Overview
    this._reset();
    this._history("replaceState");
    this._render();
    this.scrollTop = 0;
  }

  _reset() {
    this._setView({ tab: "overview", sub: HOME_SUB });
  }

  // ------------------------------------------------------------------ idle

  _idle() {
    const last = Number(localStorage.getItem(ACTIVE_KEY));
    return last > 0 && Date.now() - last > IDLE_AFTER;
  }

  _touch(now = false) {
    if (!now && Date.now() - this._touched < 2000) return;
    this._touched = Date.now();
    localStorage.setItem(ACTIVE_KEY, String(this._touched));
  }

  // Something typed or changed that has not been sent yet
  _unsaved() {
    if (this._tab === "settings" && this._dirty) return true;
    return this._dialog.open && this._dialogDirty;
  }

  _checkIdle() {
    if (document.hidden || !this._idle() || this._unsaved()) return;
    this._touch(true);
    this._range = localStorage.getItem("truenas.range") || "24h";
    if (this._dialogs.length) {
      this._goHome = true;
      history.go(-this._dialogs.length);
    } else if (!this._isHome) {
      this._reset();
      this._history("replaceState");
      this._render();
      this.scrollTop = 0;
    }
  }

  // ---------------------------------------------------------------- dialog

  // Draw the dialog as a history step; the same key again replaces what is shown
  _show(key, draw) {
    const top = this._dialogs.at(-1);
    this._fetching = null;
    if (top?.key === key) {
      top.draw = draw;
    } else {
      this._dialogs.push({ key, draw });
      this._history("pushState");
    }
    draw();
  }

  _openDialog(html) {
    this._dialogDirty = false;
    this._dialog.innerHTML = html;
    if (!this._dialog.open) this._dialog.showModal();
  }

  // Closed by a button or Escape: drop its history steps too
  _onDialogClose() {
    const steps = this._dialogs.length;
    if (this._dialog.open || !steps) return;
    this._dialogs = [];
    this._fetching = null;
    history.go(-steps);
  }

  _restore() {
    const saved = (key) => localStorage.getItem(`truenas.${key}`);
    const tab = saved("tab");
    // Earlier versions saved tabs that are now pages inside one
    if (tab) this._go(tab, false);
    for (const [main, subs] of Object.entries(SUBS)) {
      const sub = saved(`sub.${main}`);
      if (subs.some(([id]) => id === sub)) this._sub[main] = sub;
    }
  }

  // A tab, or a page inside one
  _go(target, save = true) {
    const parent = Object.keys(SUBS).find((main) => SUBS[main].some(([id]) => id === target));
    if (target === "storage") this._sub.storage = "pools";
    else if (target === "system") this._sub.system = "host";
    else if (target === "tasks") this._sub.tasks = ""; // picked when drawn: a failure first
    else if (parent) this._sub[parent] = target;
    const tab = parent || target;
    if (tab !== "settings" && !TABS.some(([id]) => id === tab)) return;
    this._tab = tab;
    if (save) this._save();
  }

  _save() {
    localStorage.setItem("truenas.tab", this._tab);
    for (const [main, sub] of Object.entries(this._sub)) localStorage.setItem(`truenas.sub.${main}`, sub);
  }

  // ----------------------------------------------------------------- shell

  _build() {
    if (this._main) return;
    this.shadowRoot.innerHTML = `<style>${STYLE}</style>
      <header>
        <div class="bar">
          <ha-menu-button></ha-menu-button>
          <button class="back" data-back aria-label="Back" hidden><ha-icon icon="mdi:arrow-left"></ha-icon></button>
          <h1>TrueNAS</h1>
          <select id="instance" aria-label="TrueNAS system" hidden></select>
          <button class="gear" data-tab="settings" aria-label="Settings" hidden><ha-icon icon="mdi:tune"></ha-icon></button>
        </div>
        <nav role="tablist">${TABS.map(
          ([id, label, icon]) =>
            `<button role="tab" data-tab="${id}"><ha-icon icon="${icon}"></ha-icon>${label}</button>`
        ).join("")}</nav>
      </header>
      <main></main>
      <dialog></dialog>
      <div class="toast" role="status" hidden></div>`;
    this._main = this.shadowRoot.querySelector("main");
    this._dialog = this.shadowRoot.querySelector("dialog");
    this._toast = this.shadowRoot.querySelector(".toast");
    this.shadowRoot.addEventListener("click", (ev) => this._onClick(ev));
    this.shadowRoot.querySelector("#instance").addEventListener("change", (ev) => {
      this._selected = ev.target.value;
      this._render();
    });
    // error events don't bubble, so listen while capturing
    this._main.addEventListener("error", (ev) => ev.target.tagName === "IMG" && ev.target.remove(), true);
    this._main.addEventListener("toggle", (ev) => {
      const group = ev.target.dataset?.group;
      // Groups opened by the search box are not remembered
      if (group && !this._search.trim()) this._open[ev.target.open ? "add" : "delete"](group);
    }, true);
    this._dialog.addEventListener("close", () => this._onDialogClose());
    // Escape on a second level goes back one level, not all the way out
    this._dialog.addEventListener("cancel", (ev) => {
      if (this._dialogs.length < 2 || !ev.cancelable) return;
      ev.preventDefault();
      history.back();
    });
    this._dialog.addEventListener("input", () => (this._dialogDirty = true));
    this._main.addEventListener("change", (ev) => ev.target.closest("form.form") && (this._dirty = true));
    this._main.addEventListener("input", (ev) => {
      if (ev.target.closest("form.form")) this._dirty = true;
      if (ev.target.id !== "search") return;
      this._search = ev.target.value;
      this._filter();
    });
    this._syncMenu();
    this._render();
  }

  _syncMenu() {
    const menu = this.shadowRoot?.querySelector("ha-menu-button");
    if (!menu) return;
    menu.hass = this._hass;
    menu.narrow = this._narrow;
  }

  _render() {
    if (!this._main) return;
    const admin = Boolean(this._hass?.user?.is_admin);
    if (this._hass && !admin && this._tab === "settings") this._tab = "overview";
    this.shadowRoot.querySelectorAll("nav button").forEach((b) => {
      b.setAttribute("aria-selected", String(b.dataset.tab === this._tab));
    });
    this.shadowRoot.querySelector(".back").hidden = this._isHome;
    this.shadowRoot.querySelector("ha-menu-button").hidden = !this._isHome;
    const gear = this.shadowRoot.querySelector(".gear");
    gear.hidden = !admin;
    gear.setAttribute("aria-pressed", String(this._tab === "settings"));

    const all = this._data?.instances || [];
    const select = this.shadowRoot.querySelector("#instance");
    select.hidden = all.length < 2;
    select.innerHTML = all
      .map((i) => `<option value="${esc(i.entry_id)}" ${i === this._inst ? "selected" : ""}>${esc(i.name)}</option>`)
      .join("");

    const inst = this._inst;
    if (this._error || !inst) {
      const text = this._error || (this._data ? "No TrueNAS is loaded." : "Loading…");
      this._main.innerHTML = `<div class="empty">${esc(text)}</div>`;
      return;
    }

    // Keep the search box focused across live refreshes
    const focused = this.shadowRoot.activeElement?.id === "search";
    const scroll = this.scrollTop;
    this._limits = inst.limits || this._limits;
    // Live refreshes must not wipe a half-edited settings form
    if (this._tab === "settings" && this._main.querySelector(`form[data-entry="${inst.entry_id}"]`)) return;
    let subs = SUBS[this._tab];
    let page = subs ? this._sub[this._tab] : this._tab;
    const items = (id) => inst[TASKS[id].kind] || [];
    const broken = (id) => this._tab === "tasks" && items(id).some(failed);
    if (this._tab === "tasks") {
      subs = subs.filter(([id]) => items(id).length);
      if (!subs.some(([id]) => id === page)) {
        page = (subs.find(([id]) => broken(id)) || subs[0])?.[0] || "cron";
        this._sub.tasks = page;
      }
    }
    const switcher = subs?.length
      ? `<div class="subnav"><div class="seg ${subs.length > 4 ? "many" : ""}" role="group">${subs
          .map(([id, label]) => `<button data-tab="${id}" aria-pressed="${id === page}"
            ${broken(id) ? `aria-label="${label}, has a failure"` : ""}>${label}${broken(id) ? '<span class="dot"></span>' : ""}</button>`)
          .join("")}</div></div>`
      : "";
    const body = this._tab === "tasks" ? this._taskPage(inst, page) : this[`_${page}`](inst);
    this._main.innerHTML = this._banners(inst) + switcher + body;
    this._filter();
    if (focused) {
      const input = this._main.querySelector("#search");
      input?.focus();
      input?.setSelectionRange(input.value.length, input.value.length);
    }
    this._drawSankeys(inst);
    this._drawCharts(this._main);
    if (this._tab === "settings") this._loadSettings(inst);
    if (this._tab === "apps" && !this._statsAt) this._loadStats();
    this.scrollTop = scroll;
  }

  _banners(inst) {
    const out = [];
    if (!inst.connected) out.push(`<div class="card banner bad">Not connected to TrueNAS. Showing the last data.</div>`);
    if (inst.orphans && this._hass.user?.is_admin && ["overview", "settings"].includes(this._tab)) {
      out.push(`<div class="card banner">${inst.orphans} entities no longer exist on TrueNAS.
        <a href="/config/repairs" data-nav="/config/repairs">Review and remove them in Repairs</a></div>`);
    }
    return out.join("");
  }

  // ------------------------------------------------------------- fragments

  _tile(label, value) {
    return `<div class="card"><div class="label">${esc(label)}</div><div class="big">${esc(value)}</div></div>`;
  }

  _pill(text, tone) {
    return `<span class="pill ${tone}">${esc(text)}</span>`;
  }

  // The initial shows when an app has no logo or it fails to load
  _logo(app) {
    const img = /^https:\/\//.test(app.icon)
      ? `<img src="${esc(app.icon)}" alt="" loading="lazy" referrerpolicy="no-referrer">`
      : "";
    return `<div class="logo" aria-hidden="true">${esc(app.name.charAt(0).toUpperCase())}${img}</div>`;
  }

  _meter(percent) {
    const p = Math.max(0, Math.min(100, Number(percent) || 0));
    const tone = p >= this._limits.pool_critical ? "bad" : p >= this._limits.pool_warn ? "warn" : "";
    return `<div class="meter"><i class="${tone}" style="width:${p}%"></i></div>`;
  }

  _button(label, kind, action, uid, { danger = false, solid = false, disabled = false } = {}) {
    const busy = this._busy.has(`${kind}.${uid ?? ""}`);
    return `<button class="act ${danger ? "danger" : ""} ${solid ? "solid" : ""}" data-kind="${kind}" data-action="${action}"
      data-uid="${esc(uid ?? "")}" ${disabled || busy ? "disabled" : ""}>${busy ? "Working…" : label}</button>`;
  }

  _temp(celsius) {
    const n = Number(celsius);
    if (!n) return "—";
    const unit = this._hass?.config?.unit_system?.temperature || "°C";
    return `${num(unit === "°F" ? n * 1.8 + 32 : n, 0)} ${unit}`;
  }

  _rangePicker() {
    return `<div class="seg" role="group" aria-label="Graph range">${Object.keys(RANGES)
      .map((r) => `<button data-range="${r}" aria-pressed="${r === this._range}">${r}</button>`)
      .join("")}</div>`;
  }

  // series: [{ id: entity_id, label }]
  _chart(title, series) {
    const shown = series.filter((s) => s.id);
    if (!shown.length) return "";
    return `<div class="card"><div class="name">${esc(title)}</div>
      <div class="chart" data-series="${esc(JSON.stringify(shown))}"></div></div>`;
  }

  // Cards on a phone, a table on a wide screen. columns: [heading, cell, isNumber]
  _list(items, { columns, card, attrs = () => "", empty = "" }) {
    if (!items.length) return empty ? `<div class="empty">${empty}</div>` : "";
    if (!this._media.matches) return `<div class="grid">${items.map(card).join("")}</div>`;
    return this._table(
      columns.map(([heading, , number]) => `<th class="${number ? "num" : ""}">${heading}</th>`).join(""),
      items
        .map((item) => `<tr ${attrs(item)}>${columns
          .map(([, cell, number]) => `<td class="${number ? "num" : ""}">${cell(item)}</td>`)
          .join("")}</tr>`)
        .join("")
    );
  }

  _table(head, rows) {
    return `<div class="card tablewrap"><table><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table></div>`;
  }

  _actions(html) {
    return `<div class="actions">${html}</div>`;
  }

  // ------------------------------------------------------------------ tabs

  // What is wrong right now, apart from TrueNAS's own alerts
  _problems(inst) {
    const out = [];
    const add = (tab, text, tone = "bad") => out.push({ tab, text, tone });
    inst.pool.filter((p) => !p.healthy).forEach((p) => add("pools", `Pool ${p.name} is ${p.status}`));
    const { pool_warn, pool_critical, disk_temp } = this._limits;
    inst.pool.filter((p) => p.usage >= pool_warn).forEach((p) =>
      add("pools", `Pool ${p.name} is ${num(p.usage, 0)} % full`, p.usage >= pool_critical ? "bad" : "warn"));
    inst.disk.filter((d) => disk_temp && d.temperature >= disk_temp).forEach((d) =>
      add("disks", `Disk ${d.name} is running hot`, "warn"));
    inst.disk.filter((d) => d.health?.reasons?.length).forEach((d) =>
      add("disks", `Disk ${d.name}: ${d.health.reasons.join(", ")}`, d.health.level === "bad" ? "bad" : "warn"));
    inst.app.filter((a) => a.state === "CRASHED").forEach((a) => add("apps", `App ${a.name} crashed`));
    this._allTasks(inst).filter(failed).forEach((t) =>
      add(t.page, `${t.type} "${t.title}" failed`));
    inst.vm.filter((v) => v.autostart && !v.running).forEach((v) =>
      add("vms", `VM ${v.name} should be running`, "warn"));
    inst.service.filter((v) => v.enable && !v.running && !v.ignored).forEach((v) =>
      add("services", `Service ${v.service} starts at boot but is stopped`, "warn"));
    return out;
  }

  _allTasks(inst) {
    return Object.entries(TASKS).flatMap(([page, { kind, type, title }]) =>
      (inst[kind] || []).map((t) => ({ page, type, title: title(t), state: t.state })));
  }

  _hasUpdate(app) {
    return app.update_available || app.image_updates_available;
  }

  _updateButton(app) {
    const action = app.update_available ? "update" : "pull";
    return this._button("Update", "app", action, app.uid, { solid: true, disabled: app.state !== "RUNNING" });
  }

  _updateText(app) {
    if (!app.update_available) return "New container image";
    return app.latest_version && app.latest_version !== app.version
      ? `${app.version} → ${app.latest_version}`
      : "New version";
  }

  _systemUpdate(inst) {
    return inst.system.update_available && !inst.system.update_skipped;
  }

  _systemUpdateCard(inst) {
    const s = inst.system;
    return `<div class="card banner update"><div class="name">TrueNAS ${esc(s.version)} → ${esc(s.update_version)}</div>
      <div class="label">${s.update_skipped ? "You skipped this version. " : ""}Install it from the TrueNAS web page.</div></div>`;
  }

  _updates(inst) {
    const apps = inst.app.filter((a) => this._hasUpdate(a)).sort((a, b) => a.name.localeCompare(b.name));
    const system = this._systemUpdate(inst) ? this._systemUpdateCard(inst) : "";
    if (!apps.length && !system) return "";
    const note = (a) => esc(this._updateText(a)) + (a.state === "RUNNING" ? "" : " · start the app to update it");
    const list = this._list(apps, {
      columns: [
        ["App", (a) => this._appLink(a)],
        ["Update", note],
        ["", (a) => this._actions(this._updateButton(a))],
      ],
      card: (a) => `<div class="card update"><div class="row">
          <div class="grow">${this._appLink(a, `<div class="label">${note(a)}</div>`)}</div>
          ${this._updateButton(a)}</div></div>`,
    });
    return `<h2>Updates available</h2>${system}${list}`;
  }

  // A count that opens its tab
  _stat(tab, label, value, detail, tone = "") {
    return `<button class="card stat" data-tab="${tab}"><div class="label">${esc(label)}</div>
      <div class="big ${tone}">${esc(value)}</div><div class="label">${esc(detail)}</div></button>`;
  }

  _overview(inst) {
    const problems = this._problems(inst);
    const serious = inst.alert.filter((a) => !["INFO", "NOTICE"].includes(a.level)).length;
    const total = problems.length + serious;

    const apps = inst.app;
    const running = apps.filter((a) => a.state === "RUNNING").length;
    const onPurpose = apps.filter((a) => a.state === "STOPPED" && this._limits.ignored_apps.includes(a.uid)).length;
    const stopped = apps.filter((a) => a.state === "STOPPED").length - onPurpose;
    const crashed = apps.filter((a) => a.state === "CRASHED").length;
    const other = apps.length - running - stopped - crashed - onPurpose;
    const appUpdates = apps.filter((a) => this._hasUpdate(a)).length;
    const systemUpdate = this._systemUpdate(inst);
    const updates = appUpdates + (systemUpdate ? 1 : 0);
    const updateNames = [
      systemUpdate ? "TrueNAS" : "",
      appUpdates ? `${appUpdates} app${appUpdates > 1 ? "s" : ""}` : "",
    ].filter(Boolean).join(" · ");
    const tasks = this._allTasks(inst);
    const failed = tasks.filter((t) => ["FAILED", "ERROR"].includes(t.state)).length;
    const busy = tasks.filter((t) => ["RUNNING", "WAITING"].includes(t.state)).length;
    const healthy = inst.pool.filter((p) => p.healthy).length;
    const vms = inst.vm.filter((v) => v.running).length;
    const services = inst.service.filter((v) => v.running).length;
    const down = inst.service.filter((v) => v.enable && !v.running && !v.ignored).length;

    return `
      <div class="card banner ${total ? "bad" : "good"}">
        <div class="big">${total ? `${total} problem${total > 1 ? "s" : ""}` : "All good"}</div>
        ${total ? "" : `<div class="label">No errors on ${esc(inst.system.hostname)}.</div>`}
      </div>
      ${problems
        .map((p) => `<button class="card banner problem ${p.tone === "bad" ? "bad" : ""}" data-tab="${p.tab}">${esc(p.text)}</button>`)
        .join("")}
      ${this._updates(inst)}
      <div class="tiles stats">
        ${this._stat("apps", "Apps running", `${running} of ${apps.length}`,
          [`${stopped} stopped`, onPurpose ? `${onPurpose} off on purpose` : "", crashed ? `${crashed} crashed` : "", other ? `${other} changing` : ""].filter(Boolean).join(" · "),
          crashed ? "bad" : "")}
        ${this._stat(systemUpdate && !appUpdates ? "system" : "apps", "Updates", updates, updates ? updateNames : "up to date", updates ? "warn" : "")}
        ${this._stat("storage", "Healthy pools", `${healthy} of ${inst.pool.length}`,
          healthy < inst.pool.length ? "needs attention" : "no faults", healthy < inst.pool.length ? "bad" : "")}
        ${this._stat("tasks", "Failed tasks", failed, `${busy} running · ${tasks.length} total`, failed ? "bad" : "")}
        ${this._stat("vms", "VMs running", `${vms} of ${inst.vm.length}`, `${inst.vm.length - vms} stopped`)}
        ${this._stat("services", "Services running", services,
          down ? `${down} expected but stopped` : "nothing unexpected", down ? "warn" : "")}
      </div>
      ${inst.alert.length ? `<h2>TrueNAS alerts</h2>${this._alerts(inst.alert)}` : ""}`;
  }

  _ups({ ups }) {
    if (!ups) return "";
    const value = (v, unit) => (v === null ? "—" : `${v}${unit}`);
    const bad = ups.status !== "On mains power";
    return `<div class="card banner ${bad ? "bad" : ""}"><div class="name">UPS: ${esc(ups.status)}</div>
      <div class="label">Battery ${value(ups.charge, " %")} · ${ups.runtime === null ? "runtime —" : `${Math.round(ups.runtime / 60)} min left`}
        · load ${value(ups.load, " %")}</div>
      ${ups.replace_battery ? `<div class="label bad">The battery needs replacing</div>` : ""}</div>`;
  }

  _host(inst) {
    const s = inst.system;
    const e = inst.entities;
    return `
      ${s.update_available ? this._systemUpdateCard(inst) : ""}
      ${this._ups(inst)}
      <div class="tiles">
        ${this._tile("Host", s.hostname)}
        ${this._tile("Version", s.version)}
        ${this._tile("Uptime", since(s.uptimeEpoch))}
        ${this._tile("CPU", `${num(s.cpu_usage)} %`)}
        ${this._tile("Memory", `${num(s["memory-usage_percent"], 0)} %`)}
        ${this._tile("CPU temperature", this._temp(s.cpu_temperature))}
        ${this._tile("Load 1 / 5 / 15 min", [s.load_shortterm, s.load_midterm, s.load_longterm].map((v) => num(v)).join(" / "))}
        ${this._tile("ZFS cache", bytes(s["cache_size-arc_value"]))}
      </div>
      <h2>History</h2>
      <div class="toolbar">${this._rangePicker()}</div>
      <div class="grid">
        ${this._chart("CPU usage", [{ id: e.cpu, label: "CPU" }])}
        ${this._chart("Memory usage", [{ id: e.memory, label: "Memory" }])}
        ${this._chart("CPU temperature", [{ id: e.temperature, label: "Temperature" }])}
        ${this._chart("Load", [{ id: e.load, label: "Load" }])}
        ${inst.interface
          .map((i) => this._chart(`Network ${i.name}`, [{ id: i.rx_entity, label: "Received" }, { id: i.tx_entity, label: "Sent" }]))
          .join("")}
      </div>
      ${this._hass.user?.is_admin
        ? `<h2>Power</h2>
          <div class="card">
            <div class="label">Restarting or shutting down the NAS also stops everything running on it.</div>
            <div class="actions">
              ${this._button("Reboot", "system", "reboot", null, { danger: true })}
              ${this._button("Shut down", "system", "shutdown", null, { danger: true })}
            </div>
          </div>`
        : ""}`;
  }

  _settings(inst) {
    return `<form class="form" data-entry="${esc(inst.entry_id)}"><div class="empty">Loading…</div></form>
      <h2>Alert webhook</h2>
      <div class="card">
        <div class="label">In TrueNAS, add an alert service of type Slack (System, Alert Settings) with this URL, and
          alerts reach Home Assistant at once as the <b>truenas_webhook</b> event. Treat the URL like a password.</div>
        <input readonly value="${esc(inst.webhook_url)}" aria-label="Webhook URL" style="width:100%;margin-top:8px">
      </div>`;
  }

  get _fahrenheit() {
    return this._hass.config?.unit_system?.temperature === "°F";
  }

  async _loadSettings(inst) {
    const form = this._main.querySelector("form.form");
    let reply;
    try {
      reply = await this._hass.callWS({ type: "truenas/settings", entry_id: inst.entry_id });
    } catch (err) {
      form.innerHTML = `<div class="card banner bad">${esc(err?.message || err)}</div>`;
      return;
    }
    if (!form.isConnected) return;
    this._dirty = false;
    const { values: v, choices } = reply;
    const checks = (name, label, empty, text = (c) => c) => `<div class="field"><div class="label">${label}</div>
      ${choices[name].length
        ? `<div class="checks">${choices[name].map((c) => `<label class="check"><input type="checkbox" name="${name}" value="${esc(c)}"
            ${v[name].includes(c) ? "checked" : ""}>${esc(text(c))}</label>`).join("")}</div>`
        : `<div class="label">${empty}</div>`}</div>`;
    const toggle = (name, label) => `<label class="check"><input type="checkbox" name="${name}" ${v[name] ? "checked" : ""}>${label}</label>`;
    const number = (name, label, min, max, value = v[name]) => `<label class="field">${label}<br>
      <input type="number" name="${name}" min="${min}" max="${max}" value="${value}" required></label>`;
    const f = this._fahrenheit;
    const temp = v.disk_temp && f ? Math.round(v.disk_temp * 1.8 + 32) : v.disk_temp;
    form.innerHTML = `
      <div class="grid wide">
        <div class="card"><h2>Warnings</h2>
          ${number("pool_warn", "Warn when a pool is this full (%)", 1, 100)}
          ${number("pool_critical", "Treat it as critical at (%)", 1, 100)}
          ${number("disk_temp", `Warn when a disk is this hot (${f ? "°F" : "°C"}, 0 is off)`, 0, f ? 212 : 100, temp)}
          ${checks("ignored_services", "Services that are off on purpose", "No services.")}
          ${checks("ignored_apps", "Apps that are stopped on purpose", "No apps.")}
        </div>
        <div class="card"><h2>Phone notifications</h2>
          ${checks("notify", "Send to", "No phones found. Sign in to the Home Assistant app on one.", (c) => c.replace("mobile_app_", ""))}
          ${checks("notify_types", "Send about", "", (c) => NOTIFY_LABELS[c] || c)}
        </div>
        <div class="card"><h2>Monitoring and access</h2>
          ${checks("datasets", "Datasets to monitor (none ticked means all)", "No datasets.")}
          ${toggle("dataset_children", "Include datasets inside the ticked ones")}
          ${number("refresh_interval", "Seconds between checks of TrueNAS", 30, 600)}
          <label class="field">Scrutiny address (optional)<br>
            <input type="url" name="scrutiny_url" value="${esc(v.scrutiny_url)}" placeholder="http://nas:31054"></label>
          <label class="field">This panel<br>
            <select name="panel">${[["sidebar", "Show in the sidebar"], ["hidden", "Hide from the sidebar (open at /truenas)"], ["off", "Turn off"]]
              .map(([value, label]) => `<option value="${value}" ${v.panel === value ? "selected" : ""}>${label}</option>`).join("")}</select></label>
          <div class="label">If turned off, turn it back on under Settings &gt; Devices &amp; services &gt; TrueNAS &gt; Configure.</div>
          ${toggle("admin_only", "Only admins can open this panel")}
        </div>
      </div>
      <div class="savebar"><button class="act solid" type="submit">Save</button>
        <span class="label">Saving restarts the integration, which takes a few seconds.</span></div>`;
    form.onsubmit = (ev) => {
      ev.preventDefault();
      this._saveSettings(inst.entry_id, form);
    };
  }

  async _saveSettings(entryId, form) {
    const data = new FormData(form);
    const settings = {};
    for (const name of ["datasets", "ignored_services", "ignored_apps", "notify", "notify_types"]) settings[name] = data.getAll(name);
    for (const name of ["dataset_children", "admin_only"]) settings[name] = data.has(name);
    for (const name of ["pool_warn", "pool_critical", "disk_temp", "refresh_interval"]) settings[name] = Number(data.get(name));
    if (settings.disk_temp && this._fahrenheit) settings.disk_temp = Math.round((settings.disk_temp - 32) / 1.8);
    settings.panel = data.get("panel");
    settings.scrutiny_url = data.get("scrutiny_url").trim();
    try {
      await this._hass.callWS({ type: "truenas/save_settings", entry_id: entryId, settings });
      this._dirty = false;
      this._notify("Settings saved");
    } catch (err) {
      this._notify(`Could not save: ${err?.message || err}`);
    }
  }

  // Warnings and worse are listed one by one; info alerts are bundled by type
  _alerts(alerts) {
    const text = (a) => esc(String(a.message).replace(/<[^>]+>/g, " "));
    const info = (a) => ["INFO", "NOTICE"].includes(a.level);
    const single = alerts
      .filter((a) => !info(a))
      .map((a) => `<div class="card banner ${a.level === "WARNING" ? "" : "bad"}">
        <div class="label">${esc(a.level)}</div>${text(a)}
        <div class="actions">${this._button("Clear", "alert", "dismiss", a.uid)}</div></div>`)
      .join("");

    const groups = new Map();
    alerts.filter(info).forEach((a) => groups.set(a.klass, [...(groups.get(a.klass) || []), a]));
    const bundled = [...groups]
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([klass, items]) => `<details class="card banner info" data-group="${esc(klass)}" ${this._open.has(klass) ? "open" : ""}>
        <summary>${esc(this._klassName(klass))} (${items.length})</summary>
        ${items
          .map((a) => `<div class="row item"><div class="grow">${text(a)}</div>${this._button("Clear", "alert", "dismiss", a.uid)}</div>`)
          .join("")}
        ${items.length > 1 ? `<div class="actions">${this._button(`Clear all ${items.length}`, "alert_group", "dismiss", klass)}</div>` : ""}
      </details>`)
      .join("");
    return single + bundled;
  }

  // "ScrubFinished" -> "Scrub Finished"
  _klassName(klass) {
    return String(klass).replace(/([a-z0-9])([A-Z])/g, "$1 $2").replace(/([A-Z]+)([A-Z][a-z])/g, "$1 $2");
  }

  _pools(inst) {
    const used = (p) => p.total - p.available;
    const scrub = (p) => `${esc(p.scrub_state)} ${p.scrub_end ? `· ${when(p.scrub_end)}` : ""}`;
    const status = (p) => this._pill(p.status, p.healthy ? "good" : "bad");
    const button = (p) => (p.name === "boot-pool" ? "" : this._button("Scrub now", "pool", "scrub", p.uid));
    const list = this._list(inst.pool, {
      columns: [
        ["Pool", (p) => `<span class="name">${esc(p.name)}</span>`],
        ["Status", status],
        ["Usage", (p) => `${this._meter(p.usage)}<span class="label">${num(p.usage, 0)} %</span>`],
        ["Used", (p) => bytes(used(p)), true],
        ["Free", (p) => bytes(p.available), true],
        ["Total", (p) => bytes(p.total), true],
        ["Last scrub", scrub],
        ["", (p) => this._actions(button(p))],
      ],
      card: (p) => `<div class="card">
        <div class="row"><div class="grow name">${esc(p.name)}</div>${status(p)}</div>
        ${this._meter(p.usage)}
        <div class="label">${bytes(used(p))} of ${bytes(p.total)} used (${num(p.usage, 0)} %) · ${bytes(p.available)} free</div>
        <div class="label">Last scrub: ${scrub(p)}</div>
        ${button(p) ? this._actions(button(p)) : ""}</div>`,
    });
    return `${list}
      <h2>Breakdown</h2>
      <div class="grid wide">${inst.pool
        .filter((p) => inst.dataset.some((d) => d.pool === p.name))
        .map((p) => `<div class="card sankey" data-sankey="${esc(p.name)}"></div>`)
        .join("")}</div>
      <h2>Free space</h2>
      <div class="toolbar">${this._rangePicker()}</div>
      <div class="grid">${inst.pool.map((p) => this._chart(p.name, [{ id: p.free_entity, label: "Free" }])).join("")}</div>`;
  }

  _shares(inst) {
    const shares = [...(inst.share || [])].sort((a, b) => a.name.localeCompare(b.name) || a.kind.localeCompare(b.kind));
    const where = (s) => `${esc(s.path)}${s.readonly ? " · read only" : ""}`;
    const state = (s) => (s.enabled ? this._pill("On", "good") : this._pill("Turned off", "idle"));
    const button = (s) => (s.enabled
      ? this._button("Turn off", "share", "disable", `${s.kind}-${s.id}`, { danger: true })
      : this._button("Turn on", "share", "enable", `${s.kind}-${s.id}`));
    return this._list(shares, {
      empty: "No shares.",
      columns: [
        ["Share", (s) => `<span class="name">${esc(s.name)}</span>${s.comment ? `<div class="label">${esc(s.comment)}</div>` : ""}`],
        ["Type", (s) => esc(s.kind)],
        ["Path", where],
        ["State", state],
        ["", (s) => this._actions(button(s))],
      ],
      card: (s) => `<div class="card">
        <div class="row"><div class="grow"><div class="name">${esc(s.name)}</div>
          <div class="label">${where(s)}</div>
          ${s.comment ? `<div class="label">${esc(s.comment)}</div>` : ""}</div>
          ${this._pill(s.kind, s.enabled ? "good" : "idle")}</div>
        ${this._actions(`${button(s)}${s.enabled ? "" : this._pill("Turned off", "idle")}`)}</div>`,
    });
  }

  // A live number; _loadStats fills these in place
  _live(app, key) {
    return `<span data-live="${esc(app.uid)}" data-key="${key}">${esc(this._statText(app.uid, key))}</span>`;
  }

  _statText(uid, key) {
    const stat = this._stats[uid];
    const app = this._inst?.app.find((a) => a.uid === uid);
    if (!stat || app?.state !== "RUNNING") return "—";
    if (key === "cpu") return `${num(stat.cpu)} %`;
    if (key === "memory") return bytes(stat.memory);
    return `${bytes(stat[key])}/s`;
  }

  async _loadStats() {
    const inst = this._inst;
    const watching = this._tab === "apps" || (this._dialog.open && this._dialog.querySelector("[data-live]"));
    if (!inst || !watching || this._statsBusy || document.hidden) return;
    this._statsBusy = true;
    this._statsAt = Date.now();
    try {
      this._stats = await this._hass.callWS({ type: "truenas/app_stats", entry_id: inst.entry_id });
    } catch {
      this._stats = {};
    }
    this._statsBusy = false;
    this.shadowRoot.querySelectorAll("[data-live]").forEach((el) => {
      el.textContent = this._statText(el.dataset.live, el.dataset.key);
    });
  }

  _appLink(app, under = "") {
    return `<button class="applink" data-app="${esc(app.uid)}" aria-label="Details for ${esc(app.name)}">${this._logo(app)}
      <span><div class="name">${esc(app.name)}</div>${under}</span></button>`;
  }

  // "at least" when the app was already running the first time it was seen
  _uptime(app) {
    if (!app.since) return "";
    const minutes = Math.max(0, Math.floor((Date.now() - new Date(app.since)) / 60000));
    const days = Math.floor(minutes / 1440);
    const hours = Math.floor((minutes % 1440) / 60);
    const text = days ? `${days} d ${hours} h` : hours ? `${hours} h ${minutes % 60} min` : `${minutes} min`;
    return app.since_exact ? text : `at least ${text}`;
  }

  _appDetails(uid) {
    this._show(`app:${uid}`, () => this._drawAppDetails(uid));
  }

  _drawAppDetails(uid) {
    const inst = this._inst;
    const app = inst.app.find((a) => a.uid === uid);
    if (!app) return;
    const d = app.details || {};
    const section = (title, rows) => (rows.length ? `<h4>${title}</h4>${rows.map((r) => `<div class="item">${r}</div>`).join("")}` : "");
    const link = (url, text) => `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(text)}</a>`;
    const tone = (s) => (s === "running" ? "good" : s === "crashed" ? "bad" : s === "exited" ? "idle" : "warn");
    const portal = /^https?:\/\//.test(app.portal) ? app.portal : "";
    const up = this._uptime(app);
    const facts = [
      `State: ${esc(app.state)}`,
      ...(up ? [`Uptime: ${esc(up)} <span class="label">(tracked by Home Assistant)</span>`] : []),
      `Version: ${esc(app.human_version)}`,
      `Source: ${app.custom_app ? "Custom app" : `Catalog${d.train ? `, ${esc(d.train)} train` : ""}`}`,
      ...(d.networks?.length ? [`Network: ${esc(d.networks.join(", "))}`] : []),
      ...[portal && link(portal, "Open web page"), d.home && link(d.home, "Project site"),
        ...(d.sources || []).slice(0, 3).map((s) => link(s, s.replace(/^https?:\/\//, "")))].filter(Boolean),
    ];
    this._openDialog(`<div class="detail"><div class="row">${this._logo(app)}<h3 class="grow">${esc(app.name)}</h3></div>
      ${d.description ? `<p class="label">${esc(d.description)}</p>` : ""}
      ${app.state === "RUNNING" ? section("Right now", [["CPU", "cpu"], ["Memory", "memory"], ["Network in", "rx"], ["Network out", "tx"]]
        .map(([label, key]) => `${label}: ${this._live(app, key)}`)) : ""}
      ${section("About", facts)}
      ${section("Containers", (d.containers || []).map((c) => `<div class="row"><span class="grow name">${esc(c.name)}</span>
          ${this._pill(c.state, tone(c.state))}</div><div class="label">${esc(c.image)}</div>
          ${this._hass.user?.is_admin && app.state !== "STOPPED"
            ? `<button class="act" data-logs="${esc(c.id)}" data-of="${esc(app.uid)}" data-title="${esc(c.name)}">Logs</button>` : ""}`))}
      ${section("Ports", (d.ports || []).map((p) => `<b>${esc(p.host)}</b> on the NAS → ${esc(p.container)}/${esc(p.protocol)} in the app`))}
      ${section("Storage", (d.volumes || []).map((v) => `<b>${esc(v.destination)}</b>${v.readonly ? " (read only)" : ""}
          <div class="label">${v.type === "volume" ? "Docker volume: " : ""}${esc(v.source)}</div>`))}
      ${app.state === "STOPPED" ? `<p class="label">TrueNAS lists containers, ports and storage only while an app is running.</p>` : ""}
      ${app.update_available && !app.custom_app ? `<h4>What's in the update</h4><div id="changes" class="label">Loading…</div>` : ""}
      ${d.notes ? `<details><summary>TrueNAS notes</summary><div class="pre">${esc(d.notes)}</div></details>` : ""}
      </div>
      <div class="actions"><button class="act" data-close>Close</button></div>`);
    this._dialog.scrollTop = 0;
    this._loadStats();

    const changes = this._dialog.querySelector("#changes");
    if (!changes) return;
    this._hass
      .callWS({ type: "truenas/upgrade_summary", entry_id: inst.entry_id, uid })
      .then(({ version, changelog }) => {
        changes.className = "pre";
        changes.textContent = `${version}\n${changelog || "No release notes."}`;
      })
      .catch((err) => (changes.textContent = `Could not load: ${err?.message || err}`));
  }

  // A dialog with text fetched on demand
  _fetchDialog(key, heading, message, draw) {
    this._show(key, () => this._drawFetched(heading, message, draw));
  }

  async _drawFetched(heading, message, draw) {
    const shell = (body, extra = "") =>
      this._openDialog(`<div class="detail"><h3>${esc(heading)}</h3>${body}</div>
        <div class="actions">${extra}<button class="act" data-close>Close</button></div>`);
    shell(`<p class="label">Loading…</p>`);
    const token = (this._fetching = {});
    try {
      const reply = await this._hass.callWS({ entry_id: this._inst.entry_id, ...message });
      // Ignore an answer for a dialog that has since changed
      if (token === this._fetching && this._dialog.querySelector("h3")?.textContent === heading) draw(reply, shell);
    } catch (err) {
      if (token === this._fetching) shell(`<p class="bad">${esc(err?.message || err)}</p>`);
    }
  }

  _showError(kind, uid, title) {
    this._fetchDialog(`why:${kind}.${uid}`, `Why ${title} failed`, { type: "truenas/task_error", kind, uid }, ({ error, log }, shell) =>
      shell(`${error ? `<pre class="log">${esc(error)}</pre>` : ""}${log ? `<h4>Output</h4><pre class="log">${esc(log)}</pre>` : ""}
        ${error || log ? "" : `<p class="label">TrueNAS kept no details. It forgets them when it restarts.</p>`}`));
  }

  _showLogs(uid, containerId, name) {
    this._fetchDialog(`logs:${containerId}`, `Logs: ${name}`, { type: "truenas/app_logs", uid, container_id: containerId }, (text, shell) => {
      shell(`<p class="label">Last 200 lines.</p><pre class="log">${esc(text || "Nothing logged.")}</pre>`,
        `<button class="act" data-logs="${esc(containerId)}" data-of="${esc(uid)}" data-title="${esc(name)}">Refresh</button>
         <button class="act" data-back>Back</button>`);
      const log = this._dialog.querySelector("pre.log");
      log.scrollTop = log.scrollHeight;
    });
  }

  _showSnapshots(uid) {
    const dataset = this._inst.dataset.find((d) => d.uid === uid);
    if (!dataset) return;
    this._fetchDialog(`snapshots:${uid}`, `Snapshots of ${dataset.name}`, { type: "truenas/snapshots", uid }, ({ total, snapshots }, shell) =>
      shell(snapshots.length
        ? `<p class="label">${total} snapshot${total === 1 ? "" : "s"}${total > snapshots.length ? `, newest ${snapshots.length} shown` : ""}.</p>
          ${snapshots.map((n) => `<div class="item row"><div class="grow"><div>${esc(n.name)}</div>
            <div class="label">${n.created ? esc(when(n.created * 1000)) : ""} · ${bytes(n.used)} used</div></div>
            ${this._hass.user?.is_admin ? `<button class="act danger" data-delete="${esc(n.id)}" data-of="${esc(uid)}">Delete</button>` : ""}</div>`).join("")}`
        : `<p class="label">No snapshots.</p>`));
  }

  // Deleting can't be undone, so it takes a second tap
  async _deleteSnapshot(button) {
    if (!button.dataset.sure) {
      button.dataset.sure = "1";
      button.textContent = "Tap again to delete";
      button.classList.add("solid");
      return;
    }
    button.disabled = true;
    const { delete: snapshot, of: uid } = button.dataset;
    try {
      await this._hass.callWS({ type: "truenas/delete_snapshot", entry_id: this._inst.entry_id, uid, snapshot });
      this._notify("Snapshot deleted");
    } catch (err) {
      this._notify(`Could not delete: ${err?.message || err}`);
    }
    this._showSnapshots(uid);
  }

  async _rollback(uid) {
    const inst = this._inst;
    const app = inst.app.find((a) => a.uid === uid);
    if (!app) return;
    let versions;
    try {
      ({ versions } = await this._hass.callWS({ type: "truenas/rollback_versions", entry_id: inst.entry_id, uid }));
    } catch (err) {
      this._notify(`${app.name}: ${err?.message || err}`);
      return;
    }
    if (!versions.length) {
      this._notify(`${app.name} has no earlier version to go back to`);
      return;
    }
    versions = [...versions].sort((a, b) => b.localeCompare(a, undefined, { numeric: true }));
    this._show("rollback", () => this._drawRollback(inst, app, versions));
  }

  _drawRollback(inst, app, versions) {
    const { uid } = app;
    this._openDialog(`<h3>Roll back ${esc(app.name)}?</h3>
      <p>Changes the app's version only. Its data stays as it is now, and an older version may not be able to read it.</p>
      <label>Version <select>${versions.map((v) => `<option>${esc(v)}</option>`).join("")}</select></label>
      <div class="actions"><button class="act" data-close>Cancel</button>
        <button class="act solid danger" id="ok">Roll back</button></div>`);
    this._dialog.querySelector("#ok").onclick = (ev) => {
      ev.stopPropagation();
      const version = this._dialog.querySelector("select").value;
      this._dialog.close();
      this._run(inst.entry_id, "app", "rollback", uid, app.name, version);
    };
  }

  _datasetButtons(d) {
    return `<button class="act" data-graph="${esc(d.used_entity)}" data-title="${esc(d.name)} used"
        ${d.used_entity ? "" : "disabled"}>Graph</button>
      ${this._button("Snapshot", "dataset", "snapshot", d.uid)}
      <button class="act" data-snaps="${esc(d.uid)}">Snapshots</button>`;
  }

  _datasetCard(d, label) {
    return `<div class="card" data-match="${esc(d.name.toLowerCase())}">
      <div class="name">${esc(label)}</div>
      <div class="label">${bytes(d.used)} used · ${bytes(d.available)} available</div>
      ${this._actions(this._datasetButtons(d))}</div>`;
  }

  // Datasets nested under their parents, by path. A parent that isn't monitored
  // still groups its children.
  _datasetNodes(inst) {
    const root = { children: new Map() };
    const pools = new Set(inst.dataset.map((d) => d.pool));
    inst.dataset.forEach((d) => {
      const parts = d.id.split("/");
      // With one pool its name is noise, unless the dataset is the pool itself
      const path = pools.size === 1 && parts.length > 1 ? parts.slice(1) : parts;
      let node = root;
      path.forEach((part, i) => {
        if (!node.children.has(part)) {
          const id = parts.slice(0, parts.length - path.length + i + 1).join("/");
          node.children.set(part, { id, name: part, dataset: null, children: new Map() });
        }
        node = node.children.get(part);
      });
      node.dataset = d;
    });
    return root;
  }

  _sorted(node) {
    return [...node.children.values()].sort(
      (a, b) => Boolean(b.children.size) - Boolean(a.children.size) || a.name.localeCompare(b.name)
    );
  }

  _inside(node) {
    return [...node.children.values()].reduce((sum, c) => sum + (c.dataset ? 1 : 0) + this._inside(c), 0);
  }

  _datasetLevel(node) {
    return `<div class="grid">${this._sorted(node)
      .map((n) => {
        if (!n.children.size) return this._datasetCard(n.dataset, n.name);
        const key = `ds:${n.id}`;
        return `<details class="card folder" data-group="${esc(key)}" ${this._open.has(key) ? "open" : ""}>
          <summary>${esc(n.name)} <span class="label">${n.dataset ? `${bytes(n.dataset.used)} used · ` : ""}${this._inside(n)} inside</span></summary>
          ${n.dataset ? this._datasetCard(n.dataset, `${n.name} (all of it)`) : ""}
          ${this._datasetLevel(n)}
        </details>`;
      })
      .join("")}</div>`;
  }

  // The same tree as table rows; _filter hides the rows of closed folders
  _datasetRows(node, parents = []) {
    return this._sorted(node)
      .map((n) => {
        const d = n.dataset;
        const folder = n.children.size > 0;
        const key = `ds:${n.id}`;
        const open = this._open.has(key);
        const row = `<tr data-row="${esc(n.id)}" data-parents="${esc(JSON.stringify(parents))}">
          <td><div class="row">${'<span class="indent"></span>'.repeat(parents.length)}${folder
            ? `<button class="twisty" data-toggle="${esc(key)}" aria-expanded="${open}" aria-label="${esc(n.name)}">${open ? "▾" : "▸"}</button>`
            : '<span class="indent"></span>'}<span class="${folder ? "name" : ""}">${esc(n.name)}</span>
            ${folder ? `<span class="label">${this._inside(n)} inside</span>` : ""}</div></td>
          <td class="num">${d ? bytes(d.used) : ""}</td>
          <td class="num">${d ? bytes(d.available) : ""}</td>
          <td>${d ? this._actions(this._datasetButtons(d)) : ""}</td></tr>`;
        return row + (folder ? this._datasetRows(n, [...parents, n.id]) : "");
      })
      .join("");
  }

  _datasets(inst) {
    const tree = this._datasetNodes(inst);
    const view = this._media.matches
      ? this._table(
          `<th>Dataset</th><th class="num">Used</th><th class="num">Available</th><th></th>`,
          this._datasetRows(tree)
        )
      : this._datasetLevel(tree);
    return `${this._hass.user?.is_admin
      ? `<p class="label">Choose which datasets are monitored in
          <button class="link" data-tab="settings">settings</button>.</p>`
      : ""}
      <div class="toolbar"><input id="search" type="search" placeholder="Filter datasets" value="${esc(this._search)}"></div>
      ${view}`;
  }

  _disks(inst) {
    const order = { bad: 0, warn: 1, good: 2 };
    const level = (d) => d.health?.level || "good";
    const disks = [...inst.disk].sort((a, b) => order[level(a)] - order[level(b)] || a.name.localeCompare(b.name));
    if (!disks.length) return `<div class="empty">No disks.</div>`;
    const bad = disks.filter((d) => level(d) !== "good").length;
    const source = !inst.scrutiny
      ? `<p class="label">Temperatures and errors come from TrueNAS. If you run Scrutiny, you can add its address under <b>Configure</b> for SMART details too.</p>`
      : inst.scrutiny.reachable
        ? `<p class="label">SMART results from <a href="${esc(inst.scrutiny.url)}" target="_blank" rel="noopener noreferrer">Scrutiny</a>.</p>`
        : `<div class="card banner">Can't reach Scrutiny. SMART results may be old or missing.</div>`;
    return `<div class="card banner ${bad ? "" : "good"}"><div class="big">${bad ? `${bad} disk${bad > 1 ? "s need" : " needs"} a look` : "All disks healthy"}</div></div>
      ${source}
      ${this._diskList(disks, Boolean(inst.scrutiny))}`;
  }

  _diskHealth(d) {
    const level = d.health?.level || "good";
    return this._pill(level === "good" ? "Healthy" : level === "warn" ? "Check" : "Failing", level);
  }

  _diskGraph(d, label) {
    return `<button class="act" data-graph="${esc(d.temperature_entity)}" data-title="${esc(d.name)} temperature"
      ${d.temperature_entity ? "" : "disabled"}>${label}</button>`;
  }

  _diskList(disks, scrutiny) {
    const smart = (d) => d.health?.smart;
    const zfs = (d) => d.health?.zfs;
    const show = (value, unit = "") => (value === undefined || value === null ? "—" : `${esc(value)}${unit}`);
    const sectors = (d) => {
      const m = smart(d);
      if (!m) return "—";
      if (m.media_errors !== undefined) return `${show(m.media_errors)} media`;
      return m.reallocated === undefined ? "—" : `${show(m.reallocated)} / ${show(m.pending)} / ${show(m.uncorrectable)}`;
    };
    const stale = (d) => smart(d)?.checked && Date.now() - new Date(smart(d).checked) > 7 * 864e5;
    const reasons = (d) => (d.health?.reasons || []).map((r) => `<div class="label ${d.health.level}">${esc(r)}</div>`).join("");
    const columns = [
      ["Disk", (d) => `<span class="name">${esc(d.name)}</span><div class="label">${esc(d.model)} · ${bytes(d.size)}</div>`],
      ["Health", (d) => this._diskHealth(d) + reasons(d)],
      ["Temp", (d) => this._temp(d.temperature), true],
      ["Pool", (d) => show(zfs(d)?.pool)],
      ["ZFS errors R/W/C", (d) => (zfs(d) ? `${zfs(d).read_errors} / ${zfs(d).write_errors} / ${zfs(d).checksum_errors}` : "—"), true],
    ];
    if (scrutiny) {
      columns.push(
        ["Bad sectors R/P/U", sectors, true],
        ["Wear", (d) => show(smart(d)?.wear, " %"), true],
        ["Powered on", (d) => (smart(d)?.power_on_hours ? `${num(smart(d).power_on_hours / 8766)} y` : "—"), true],
        ["SMART checked", (d) => (smart(d)?.checked ? `<span class="${stale(d) ? "warn" : ""}">${when(smart(d).checked)}</span>` : "no results")],
      );
    }
    columns.push(["", (d) => this._actions(this._diskGraph(d, "Graph"))]);
    return this._list(disks, { columns, card: (d) => this._diskCard(d, scrutiny) });
  }

  _diskCard(d, scrutiny) {
    const { zfs, smart, reasons = [], level = "good" } = d.health || {};
    const facts = [];
    const add = (label, value) => value !== undefined && value !== null && facts.push(`<div class="row fact"><span class="grow label">${label}</span><span>${esc(value)}</span></div>`);
    if (zfs) {
      add("Pool", zfs.pool);
      add("ZFS errors (read / write / checksum)", `${zfs.read_errors} / ${zfs.write_errors} / ${zfs.checksum_errors}`);
    }
    if (smart) {
      add("Reallocated sectors", smart.reallocated);
      add("Pending sectors", smart.pending);
      add("Uncorrectable sectors", smart.uncorrectable);
      add("Media errors", smart.media_errors);
      add("Wear used", smart.wear === undefined ? undefined : `${smart.wear} %`);
      if (smart.power_on_hours) add("Powered on", `${num(smart.power_on_hours / 8766)} years`);
      if (smart.checked) add("SMART checked", when(smart.checked));
    }
    const stale = smart?.checked && Date.now() - new Date(smart.checked) > 7 * 864e5;
    return `<div class="card">
      <div class="row"><div class="grow"><div class="name">${esc(d.name)}</div>
        <div class="label">${esc(d.model)} · ${bytes(d.size)}</div></div>
        <div class="big">${this._temp(d.temperature)}</div></div>
      <div class="actions">${this._diskHealth(d)}</div>
      ${reasons.map((r) => `<div class="label ${level}">${esc(r)}</div>`).join("")}
      ${facts.join("")}
      ${scrutiny && !smart ? `<div class="label">Scrutiny has no results for this disk.</div>` : ""}
      ${stale ? `<div class="label warn">SMART results are over a week old.</div>` : ""}
      ${this._actions(this._diskGraph(d, "Temperature graph"))}</div>`;
  }

  _apps(inst) {
    // Apps waiting for an update come first
    const apps = [...inst.app].sort(
      (a, b) => this._hasUpdate(b) - this._hasUpdate(a) || a.name.localeCompare(b.name)
    );
    const updates = apps.filter((a) => this._hasUpdate(a)).length;
    const state = (a) => this._pill(a.state,
      a.state === "RUNNING" ? "good" : a.state === "CRASHED" ? "bad" : a.state === "STOPPED" ? "idle" : "warn");
    const update = (a) => (this._hasUpdate(a) ? `<div class="label warn">Update: ${esc(this._updateText(a))}</div>` : "");
    const buttons = (a) => {
      const running = a.state === "RUNNING";
      const portal = /^https?:\/\//.test(a.portal) ? a.portal : "";
      return `${running || a.state === "CRASHED" || a.state === "DEPLOYING"
          ? this._button("Stop", "app", "stop", a.uid, { danger: true })
          : this._button("Start", "app", "start", a.uid)}
        ${running || a.state === "CRASHED" ? this._button("Restart", "app", "restart", a.uid) : ""}
        ${this._hasUpdate(a) ? this._updateButton(a) : ""}
        ${a.custom_app ? "" : `<button class="act" data-rollback="${esc(a.uid)}">Roll back</button>`}
        ${portal ? `<a href="${esc(portal)}" target="_blank" rel="noopener noreferrer"><button class="act">Open</button></a>` : ""}`;
    };
    const match = (a) => `class="${this._hasUpdate(a) ? "update" : ""}" data-match="${esc(a.name.toLowerCase())}"`;
    return `
      <div class="toolbar"><input id="search" type="search" placeholder="Filter ${apps.length} apps" value="${esc(this._search)}">
        ${updates ? this._pill(`${updates} update${updates > 1 ? "s" : ""}`, "warn") : ""}</div>
      ${this._list(apps, {
        empty: "No apps.",
        attrs: match,
        columns: [
          ["App", (a) => this._appLink(a)],
          ["State", state],
          ["Uptime", (a) => esc(this._uptime(a) || "—")],
          ["CPU", (a) => this._live(a, "cpu"), true],
          ["Memory", (a) => this._live(a, "memory"), true],
          ["Version", (a) => `${esc(a.human_version)}${update(a)}`],
          ["", (a) => this._actions(buttons(a))],
        ],
        card: (a) => `<div class="card ${this._hasUpdate(a) ? "update" : ""}" data-match="${esc(a.name.toLowerCase())}">
          <div class="row"><div class="grow">${this._appLink(a, `<div class="label">${esc(a.human_version)}${
              this._uptime(a) ? ` · up ${esc(this._uptime(a))}` : ""}</div>${a.state === "RUNNING"
                ? `<div class="label">CPU ${this._live(a, "cpu")} · ${this._live(a, "memory")}</div>` : ""}${update(a)}`)}</div>${state(a)}</div>
          ${this._actions(buttons(a))}</div>`,
      })}`;
  }

  _taskPage(inst, page) {
    const { kind, title: label, abort } = TASKS[page];
    const items = inst[kind] || [];
    if (!items.length) return `<div class="empty">No tasks.</div>`;

    const cron = page === "cron";
    const finished = (t) => {
      if (page === "snapshots") return when(t.datetime);
      if (t.time_finished) return when(t.time_finished);
      return cron ? "not since TrueNAS restarted" : "never";
    };
    const state = (t) => (t.state && t.state !== "unknown" ? t.state : "Not run");
    const running = (t) => ["RUNNING", "WAITING"].includes(state(t));
    const pill = (t) => this._pill(state(t), ["SUCCESS", "FINISHED"].includes(state(t)) ? "good"
      : failed(t) ? "bad" : running(t) ? "warn" : "idle");
    const progress = (t) => (running(t) && t.job_percent
      ? this._meter(t.job_percent).replace(/ class="(bad|warn)"/, "")
      : "");
    const why = (t) => (failed(t) && this._hass.user?.is_admin
      ? `<button class="act" data-why="${esc(t.uid)}" data-task="${kind}" data-title="${esc(label(t))}">Why?</button>` : "");
    const buttons = (t) => why(t) + (running(t) && abort
      ? this._button("Abort", kind, "abort", t.uid, { danger: true })
      : this._button("Run now", kind, "run", t.uid, { disabled: running(t) || (cron && !t.enabled) }));
    const off = (t) => (t.enabled ? "" : this._pill("Schedule disabled", "idle"));

    return this._list([...items].sort((a, b) => failed(b) - failed(a)), {
      columns: [
        ["Task", (t) => `<span class="name">${esc(label(t))}</span> ${off(t)}`],
        ["State", (t) => pill(t) + progress(t)],
        ...(cron ? [["Schedule", (t) => esc(t.schedule)]] : []),
        ["Last run", (t) => esc(finished(t))],
        ["", (t) => this._actions(buttons(t))],
      ],
      card: (t) => `<div class="card">
        <div class="row"><div class="grow name">${esc(label(t))}</div>${pill(t)}</div>
        <div class="label">${cron ? `${esc(t.schedule)} · ` : ""}Last run: ${esc(finished(t))}</div>
        ${progress(t)}
        ${this._actions(`${buttons(t)}${off(t)}`)}</div>`,
    });
  }

  _vms(inst) {
    const size = (v) => `${esc(v.cpu)} vCPU · ${esc(v.memory)} GiB`;
    const state = (v) => this._pill(v.status, v.running ? "good" : "idle");
    const buttons = (v) => (v.running
      ? this._button("Stop", "vm", "stop", v.uid, { danger: true }) + this._button("Restart", "vm", "restart", v.uid, { danger: true })
      : this._button("Start", "vm", "start", v.uid));
    return this._list(inst.vm, {
      empty: "No virtual machines.",
      columns: [
        ["VM", (v) => `<span class="name">${esc(v.name)}</span>`],
        ["State", state],
        ["Size", size],
        ["Autostart", (v) => (v.autostart ? "Yes" : "No")],
        ["", (v) => this._actions(buttons(v))],
      ],
      card: (v) => `<div class="card">
        <div class="row"><div class="grow"><div class="name">${esc(v.name)}</div>
          <div class="label">${size(v)}${v.autostart ? " · autostart" : ""}</div></div>${state(v)}</div>
        ${this._actions(buttons(v))}</div>`,
    });
  }

  _services(inst) {
    // Disabled services (not started at boot, or off on purpose) show only while running
    const services = inst.service
      .filter((s) => s.running || (s.enable && !s.ignored))
      .sort((a, b) => a.service.localeCompare(b.service));
    const note = (s) => (s.ignored ? "Off on purpose is fine" : s.enable ? "Starts at boot" : "Manual start");
    const state = (s) => this._pill(s.state, s.running ? "good" : "idle");
    const buttons = (s) => (s.running
      ? this._button("Stop", "service", "stop", s.uid, { danger: true }) + this._button("Restart", "service", "restart", s.uid)
      : this._button("Start", "service", "start", s.uid));
    return this._list(services, {
      empty: "No services.",
      columns: [
        ["Service", (s) => `<span class="name">${esc(s.service)}</span>`],
        ["State", state],
        ["Startup", note],
        ["", (s) => this._actions(buttons(s))],
      ],
      card: (s) => `<div class="card">
        <div class="row"><div class="grow"><div class="name">${esc(s.service)}</div>
          <div class="label">${note(s)}</div></div>${state(s)}</div>
        ${this._actions(buttons(s))}</div>`,
    });
  }

  _filter() {
    const q = this._search.trim().toLowerCase();
    this._main.querySelectorAll("[data-match]").forEach((el) => {
      el.hidden = q !== "" && !el.dataset.match.includes(q);
    });
    this._main.querySelectorAll("details.folder").forEach((el) => {
      const match = Boolean(el.querySelector("[data-match]:not([hidden])"));
      el.hidden = !match;
      el.open = q ? match : this._open.has(el.dataset.group);
    });

    // Dataset table: a search shows matches and their folders
    const rows = [...this._main.querySelectorAll("tr[data-row]")];
    const found = new Set();
    rows.filter((r) => q && r.dataset.row.toLowerCase().includes(q)).forEach((r) => {
      found.add(r.dataset.row);
      JSON.parse(r.dataset.parents).forEach((p) => found.add(p));
    });
    rows.forEach((r) => {
      const twisty = r.querySelector(".twisty");
      if (twisty) {
        const open = q ? found.has(r.dataset.row) : this._open.has(twisty.dataset.toggle);
        twisty.textContent = open ? "▾" : "▸";
        twisty.setAttribute("aria-expanded", String(open));
      }
      r.hidden = q
        ? !found.has(r.dataset.row)
        : !JSON.parse(r.dataset.parents).every((p) => this._open.has(`ds:${p}`));
    });
  }

  // ---------------------------------------------------------------- charts

  _statistics(ids) {
    const range = RANGES[this._range];
    const key = `${this._range}|${ids.join(",")}`;
    const cached = this._charts.get(key);
    if (cached && Date.now() - cached.at < CHART_TTL) return cached;
    const entry = { at: Date.now(), rows: cached?.rows };
    entry.promise = this._hass
      .callWS({
        type: "recorder/statistics_during_period",
        start_time: new Date(Date.now() - range.hours * 3600000).toISOString(),
        statistic_ids: ids,
        period: range.period,
        types: ["mean"],
      })
      .then((rows) => (entry.rows = rows));
    this._charts.set(key, entry);
    return entry;
  }

  _drawCharts(root) {
    root.querySelectorAll(".chart").forEach((el) => {
      const series = JSON.parse(el.dataset.series);
      const entry = this._statistics(series.map((s) => s.id));
      // Draw cached data at once so live refreshes don't flash
      if (entry.rows) this._plot(el, series, entry.rows);
      else el.innerHTML = `<div class="empty">Loading…</div>`;
      entry.promise
        .then((rows) => el.isConnected && this._plot(el, series, rows))
        .catch((err) => (el.innerHTML = `<div class="empty">No history: ${esc(err?.message || err)}</div>`));
    });
  }

  _plot(el, series, rows) {
    const lines = series.map((s, i) => ({
      label: s.label,
      color: series.length > 1 ? SERIES_COLORS[i] : "var(--primary-color)",
      unit: this._hass.states[s.id]?.attributes.unit_of_measurement || "",
      points: (rows[s.id] || [])
        .filter((r) => r.mean !== null && r.mean !== undefined)
        .map((r) => [new Date(r.start).getTime(), r.mean]),
    }));
    const all = lines.flatMap((l) => l.points);
    if (all.length < 2) {
      el.innerHTML = `<div class="empty">Not enough history yet.</div>`;
      return;
    }
    const xs = all.map((p) => p[0]);
    const ys = all.map((p) => p[1]);
    const [x0, x1] = [Math.min(...xs), Math.max(...xs)];
    let [y0, y1] = [Math.min(...ys), Math.max(...ys)];
    const pad = (y1 - y0) * 0.1 || Math.abs(y1) * 0.05 || 1;
    y0 = Math.max(0, y0 - pad);
    y1 += pad;
    const x = (t) => ((t - x0) / (x1 - x0 || 1)) * 100;
    const y = (v) => 100 - ((v - y0) / (y1 - y0)) * 100;
    const unit = lines[0].unit;
    const latest = () =>
      lines
        .map((l) => `${lines.length > 1 ? `<span class="key" style="background:${l.color}"></span>${esc(l.label)} ` : ""}${
          l.points.length ? `${num(l.points.at(-1)[1], 2)} ${esc(l.unit)}` : "—"}`)
        .join(" ");

    el.innerHTML = `<div class="readout">${latest()}</div>
      <div class="axis"><span>max ${num(y1, 1)} ${esc(unit)}</span></div>
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label="${esc(lines.map((l) => l.label).join(", "))} history">
        <line x1="0" y1="100" x2="100" y2="100" stroke="var(--divider-color)" vector-effect="non-scaling-stroke"/>
        ${lines
          .map((l) => `<polyline fill="none" stroke="${l.color}" stroke-width="2" stroke-linejoin="round"
            vector-effect="non-scaling-stroke" points="${l.points.map((p) => `${x(p[0]).toFixed(2)},${y(p[1]).toFixed(2)}`).join(" ")}"/>`)
          .join("")}
      </svg>
      <div class="axis"><span>${when(x0)}</span><span>min ${num(y0, 1)}</span><span>${when(x1)}</span></div>
      <div class="cross" hidden></div>`;

    const svg = el.querySelector("svg");
    const cross = el.querySelector(".cross");
    const readout = el.querySelector(".readout");
    svg.onpointermove = svg.onpointerdown = (ev) => {
      const box = svg.getBoundingClientRect();
      const t = x0 + ((ev.clientX - box.left) / box.width) * (x1 - x0);
      const nearest = (points) =>
        points.reduce((best, p) => (!best || Math.abs(p[0] - t) < Math.abs(best[0] - t) ? p : best), null);
      const first = nearest(lines.find((l) => l.points.length).points);
      readout.innerHTML = `${when(first[0])}: ${lines
        .map((l) => {
          const p = nearest(l.points);
          return `${lines.length > 1 ? `<span class="key" style="background:${l.color}"></span>` : ""}${p ? num(p[1], 2) : "—"} ${esc(l.unit)}`;
        })
        .join(" ")}`;
      cross.hidden = false;
      cross.style.left = `${(x(first[0]) / 100) * box.width}px`;
      cross.style.top = `${svg.offsetTop}px`;
      cross.style.height = `${box.height}px`;
    };
    svg.onpointerleave = () => {
      cross.hidden = true;
      readout.innerHTML = latest();
    };
  }

  // ---------------------------------------------------------------- sankey

  // The pool, then datasets nested under their nearest monitored parent. Space
  // not covered by a listed dataset becomes "Other", so totals always add up.
  _tree(inst, pool) {
    const root = { id: pool.name, name: pool.name, value: pool.total, children: [] };
    const nodes = new Map([[root.id, root]]);
    inst.dataset
      .filter((d) => d.pool === pool.name && d.id !== pool.name)
      .sort((a, b) => a.id.split("/").length - b.id.split("/").length)
      .forEach((d) => {
        const parts = d.id.split("/");
        let parent = root;
        for (let i = parts.length - 1; i > 0; i -= 1) {
          const found = nodes.get(parts.slice(0, i).join("/"));
          if (found) {
            parent = found;
            break;
          }
        }
        const node = { id: d.id, name: d.id.slice(parent.id.length + 1), value: Number(d.used) || 0, children: [] };
        nodes.set(d.id, node);
        parent.children.push(node);
      });

    const used = pool.total - pool.available;
    nodes.forEach((node) => {
      if (!node.children.length) return;
      node.children.sort((a, b) => b.value - a.value);
      const listed = node.children.reduce((sum, c) => sum + c.value, 0);
      const rest = (node === root ? used : node.value) - listed;
      if (rest > node.value * 0.005) node.children.push({ name: "Other", value: rest, muted: true, children: [] });
    });
    root.children.push({ name: "Free", value: pool.available, muted: true, children: [] });
    return { root, nodes };
  }

  // Keep the chart readable: the largest few, the rest as one
  _top(children) {
    const real = children.filter((c) => !c.muted);
    if (real.length <= 7) return children;
    const small = real.slice(6);
    return [
      ...real.slice(0, 6),
      { name: `${small.length} smaller`, value: small.reduce((sum, c) => sum + c.value, 0), muted: true, children: [] },
      ...children.filter((c) => c.muted),
    ];
  }

  _drawSankeys(inst) {
    this._main.querySelectorAll("[data-sankey]").forEach((el) => {
      const pool = inst.pool.find((p) => p.name === el.dataset.sankey);
      const { root, nodes } = this._tree(inst, pool);
      const focus = nodes.get(this._focus.get(pool.name)) || root;
      el.innerHTML = this._sankey(pool, root, focus, Math.max(280, el.clientWidth - 30));
    });
  }

  _sankey(pool, root, focus, width) {
    const scale = 300 / (focus.value || 1);
    const height = (node) => Math.max(2, node.value * scale);
    const gap = 8;
    const row = 30;
    const columns = [0, width * 0.3, width * 0.63];
    const bar = 10;
    const shapes = [];
    const labels = [];
    let bottom = 0;

    const extent = (node, depth) => {
      const kids = depth < 2 ? this._top(node.children) : [];
      const below = kids.reduce((sum, c) => sum + extent(c, depth + 1) + gap, -gap);
      return Math.max(height(node), row, below);
    };

    const place = (node, depth, y, color) => {
      const x = columns[depth];
      const h = height(node);
      const fill = node.muted ? "var(--divider-color)" : color;
      const open = node !== focus && node.children.length ? `data-focus="${esc(node.id)}" data-pool="${esc(pool.name)}"` : "";
      const chars = Math.max(6, Math.floor((width * (depth === 2 ? 0.37 : 0.3) - bar - 8) / 6.5));
      const name = node.name.length > chars ? `${node.name.slice(0, chars - 1)}…` : node.name;
      shapes.push(`<rect x="${x}" y="${y}" width="${bar}" height="${h}" rx="2" fill="${fill}" ${open}/>`);
      labels.push(`<g ${open}><title>${esc(node.name)}: ${bytes(node.value)}</title>
        <text x="${x + bar + 5}" y="${y + 11}">${esc(name)}${open ? " ›" : ""}</text>
        <text class="size" x="${x + bar + 5}" y="${y + 24}">${bytes(node.value)}</text></g>`);
      bottom = Math.max(bottom, y + Math.max(h, row));
      if (depth >= 2) return;

      let from = y;
      let to = y;
      let hue = 0;
      this._top(node.children).forEach((child) => {
        // Each first-level dataset gets its own colour, its children inherit it
        const childColor = depth === 0 && !child.muted ? HUES[hue++ % HUES.length] : color;
        const ch = height(child);
        const a = x + bar;
        const b = columns[depth + 1];
        const mid = (a + b) / 2;
        shapes.push(`<path fill="${child.muted ? "var(--divider-color)" : childColor}" opacity=".35"
          d="M${a},${from}C${mid},${from} ${mid},${to} ${b},${to}V${to + ch}C${mid},${to + ch} ${mid},${from + ch} ${a},${from + ch}Z"/>`);
        place(child, depth + 1, to, childColor);
        from += ch;
        to += extent(child, depth + 1) + gap;
      });
    };

    place(focus, 0, 0, "var(--primary-color)");
    const up = focus === root
      ? ""
      : `<button class="act" data-focus="" data-pool="${esc(pool.name)}">Back to ${esc(pool.name)}</button>`;
    return `<div class="row"><div class="grow name">${esc(focus === root ? pool.name : focus.id)}</div>${up}</div>
      <svg width="100%" viewBox="0 0 ${width} ${bottom + 4}" role="img" aria-label="${esc(pool.name)} space by dataset">
        ${shapes.join("")}${labels.join("")}</svg>`;
  }

  // --------------------------------------------------------------- actions

  _onClick(ev) {
    const node = ev.composedPath().find((n) => n.dataset && n.dataset.focus !== undefined);
    if (node) {
      const { pool, focus } = node.dataset;
      this._navigate(() => (focus ? this._focus.set(pool, focus) : this._focus.delete(pool)));
      return;
    }
    const el = ev.composedPath().find((n) => n instanceof HTMLElement && (n.tagName === "BUTTON" || n.dataset.nav));
    if (!el) return;
    const d = el.dataset;
    if (d.nav) {
      ev.preventDefault();
      history.pushState(null, "", d.nav);
      window.dispatchEvent(new CustomEvent("location-changed"));
    } else if (d.back !== undefined) {
      // In a dialog this is one level up inside it
      if (this._dialogs.length) history.back();
      else this._back();
    } else if (d.tab) {
      this._navigate(() => {
        this._go(d.tab);
        this._search = "";
      });
      this.scrollTop = 0;
    } else if (d.toggle) {
      this._open[this._open.has(d.toggle) ? "delete" : "add"](d.toggle);
      this._render();
    } else if (d.range) {
      this._range = d.range;
      localStorage.setItem("truenas.range", d.range);
      if (this._dialog.open) this._showGraph(this._graph.id, this._graph.title);
      this._render();
    } else if (d.graph) {
      this._showGraph(d.graph, d.title);
    } else if (d.close !== undefined) {
      this._dialog.close();
    } else if (d.why !== undefined) {
      this._showError(d.task, d.why, d.title);
    } else if (d.logs !== undefined) {
      this._showLogs(d.of, d.logs, d.title);
    } else if (d.snaps !== undefined) {
      this._showSnapshots(d.snaps);
    } else if (d.delete !== undefined) {
      this._deleteSnapshot(el);
    } else if (d.app !== undefined) {
      this._appDetails(d.app);
    } else if (d.rollback !== undefined) {
      this._rollback(d.rollback);
    } else if (d.kind) {
      this._confirm(d.kind, d.action, d.uid);
    }
  }

  _showGraph(id, title) {
    this._graph = { id, title };
    this._show("graph", () => this._drawGraph(id, title));
  }

  _drawGraph(id, title) {
    this._openDialog(`<h3>${esc(title)}</h3><div class="toolbar">${this._rangePicker()}</div>
      <div class="chart" data-series="${esc(JSON.stringify([{ id, label: title }]))}"></div>
      <div class="actions"><button class="act" data-close>Close</button></div>`);
    this._drawCharts(this._dialog);
  }

  _confirm(kind, action, uid) {
    const inst = this._inst;
    const whole = kind === "system" || kind === "alert_group";
    const item = whole ? null : inst[kind].find((i) => i.uid === uid);
    if (!whole && !item) return;
    let name = inst.system.hostname;
    if (kind === "alert_group") name = `all ${this._klassName(uid)} alerts`;
    else if (kind === "alert") name = `this ${this._klassName(item.klass)} alert`;
    else if (item) name = (kind === "cloudsync" && item.description) || item.name || item.service || item.dataset;
    const verbs = { start: "Start", stop: "Stop", restart: "Restart", update: "Update", pull: "Update", run: "Run", abort: "Abort",
      snapshot: "Take a snapshot of", enable: "Turn on", disable: "Turn off", dismiss: "Clear", scrub: "Scrub", reboot: "Reboot", shutdown: "Shut down" };
    const notes = [];
    const danger = ["stop", "abort", "reboot", "shutdown", "disable"].includes(action) || (kind === "vm" && action === "restart");
    if (kind === "system") notes.push("Every app, VM and share on this NAS goes down, including Home Assistant if it runs here.");
    if (action === "shutdown") notes.push("You will need to power it on by hand.");
    if (kind === "vm" && action !== "start") notes.push("If this VM runs Home Assistant, this page and all automations stop.");
    if (kind === "app" && action === "update") notes.push(`Upgrades to ${item.latest_version}.`);
    if (kind === "app" && action === "pull") notes.push("Pulls the new image and redeploys the app.");
    if (kind === "share" && action === "disable") notes.push(`Anything connected to this ${item.kind} share loses access until you turn it back on.`);
    if (kind === "cronjob") notes.push("Runs this command on the NAS now, the same as its schedule would.");
    if (kind === "app" && action === "restart") notes.push("The app's containers are redeployed.");

    // Host power needs the hostname typed, so a stray tap can't do it
    const typed = kind === "system";
    const html = `<h3>${verbs[action]} ${esc(name)}?</h3>
      ${notes.map((n) => `<p>${esc(n)}</p>`).join("")}
      ${typed ? `<label>Type <b>${esc(name)}</b> to confirm<input autocomplete="off" autocapitalize="off"></label>` : ""}
      <div class="actions"><button class="act" data-close>Cancel</button>
        <button class="act solid ${danger ? "danger" : ""}" id="ok" ${typed ? "disabled" : ""}>${kind === "share" ? verbs[action] : verbs[action].split(" ")[0]}</button></div>`;
    this._show("confirm", () => {
      this._openDialog(html);
      const ok = this._dialog.querySelector("#ok");
      const input = this._dialog.querySelector("input");
      if (input) input.oninput = () => (ok.disabled = input.value.trim().toLowerCase() !== String(name).toLowerCase());
      ok.onclick = (ev) => {
        ev.stopPropagation();
        this._dialog.close();
        this._run(inst.entry_id, kind, action, uid, name);
      };
    });
  }

  async _run(entryId, kind, action, uid, name, version) {
    const key = `${kind}.${uid ?? ""}`;
    this._busy.add(key);
    this._render();
    try {
      await this._hass.callWS({
        type: "truenas/action",
        entry_id: entryId,
        kind,
        action,
        ...(uid ? { uid } : {}),
        ...(version ? { version } : {}),
      });
      this._notify(`${name}: ${action} sent to TrueNAS`);
    } catch (err) {
      this._notify(`${name}: ${err?.message || err}`);
    } finally {
      this._busy.delete(key);
      this._render();
    }
  }

  _notify(message) {
    clearTimeout(this._toastTimer);
    this._toast.textContent = message;
    this._toast.hidden = false;
    this._toastTimer = setTimeout(() => (this._toast.hidden = true), 6000);
  }
}

if (!customElements.get("truenas-panel")) customElements.define("truenas-panel", TrueNASPanel);
