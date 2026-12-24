// Kitsap Public Meetings. Reads data/meetings.json (built by bot/site.py) and draws
// either a month calendar or a scrolling list. All dates are plain local strings
// ("2027-01-06", "17:00"), so a visitor's own time zone never shifts a meeting.
"use strict";

const $ = (id) => document.getElementById(id);
const TODAY = new Intl.DateTimeFormat("en-CA", { timeZone: "America/Los_Angeles", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());

const state = { data: null, group: "", month: TODAY.slice(0, 7), view: matchMedia("(max-width: 720px)").matches ? "list" : "month" };

/** Build an element. Text always goes in as text, never HTML: it comes from outside feeds. */
function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...children.filter((c) => c !== null && c !== undefined && c !== false));
  return el;
}

// Noon UTC keeps date arithmetic clear of daylight saving changes.
const toDate = (iso) => new Date(`${iso}T12:00:00Z`);
const fmt = (iso, opts) => toDate(iso).toLocaleDateString("en-US", { timeZone: "UTC", ...opts });
const monthName = (ym, style = "long") => fmt(`${ym}-01`, style === "long" ? { month: "long", year: "numeric" } : { month: "short" });
const addDays = (iso, n) => new Date(toDate(iso).getTime() + n * 864e5).toISOString().slice(0, 10);

function clock(t) {
  const [hr, min] = t.split(":").map(Number);
  return `${hr % 12 || 12}${min ? ":" + String(min).padStart(2, "0") : ""} ${hr < 12 ? "AM" : "PM"}`;
}
function timeText(m) {
  if (!m.start) return "All day";
  if (!m.end) return clock(m.start);
  const [a, b] = [clock(m.start), clock(m.end)];
  return a.slice(-2) === b.slice(-2) ? `${a.slice(0, -3)}–${b}` : `${a}–${b}`;
}
const safeUrl = (u) => (/^https?:\/\//i.test(u || "") ? u : null);
const color = (group) => `--g: var(--g${Math.min(state.data.groups.indexOf(group), 7)})`;
const shown = () => state.data.meetings.filter((m) => !state.group || m.group === state.group);

function months() {
  const out = [];
  let [y, m] = state.data.first.split("-").map(Number);
  for (;;) {
    const ym = `${y}-${String(m).padStart(2, "0")}`;
    if (ym > state.data.last.slice(0, 7)) return out;
    if (ym >= TODAY.slice(0, 7)) out.push(ym);
    if (++m > 12) { m = 1; y++; }
  }
}

function byDay(list) {
  const days = new Map();
  for (const m of list) days.set(m.date, [...(days.get(m.date) || []), m]);
  return days;
}

// ── Calendar ──────────────────────────────────────────────────────────────────

function drawMonth() {
  const all = months(), i = all.indexOf(state.month), days = byDay(shown());
  const step = (n, label, char) => h("button", { type: "button", "aria-label": label, disabled: !all[i + n], onclick: () => goTo(all[i + n], label) }, char);
  const first = `${state.month}-01`;
  const body = h("tbody");
  let day = addDays(first, -toDate(first).getUTCDay());
  do {
    const row = h("tr");
    for (let c = 0; c < 7; c++, day = addDays(day, 1)) row.append(drawCell(day, days.get(day) || []));
    body.append(row);
  } while (day.slice(0, 7) === state.month);

  $("view").replaceChildren(
    h("div", { class: "cal-head" }, h("h2", { "aria-live": "polite" }, monthName(state.month)),
      step(-1, "Previous month", "‹"), step(1, "Next month", "›")),
    h("table", { class: "cal" },
      h("thead", {}, h("tr", {}, ...["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].map((d) => h("th", { scope: "col" }, d)))),
      body));
}

function drawCell(day, meetings) {
  if (day.slice(0, 7) !== state.month) return h("td", { class: "out" });
  const cls = day === TODAY ? "today" : day < TODAY ? "past" : null;
  const td = h("td", { class: cls }, h("span", { class: "num" }, String(Number(day.slice(8)))));
  for (const m of meetings) {
    td.append(h("button", { type: "button", class: "chip", style: color(m.group), onclick: () => openDetail(m) },
      h("b", {}, m.start ? clock(m.start) : "All day"), m.title));
  }
  if (meetings.length) {
    const label = `${fmt(day, { month: "long", day: "numeric" })}: ${meetings.length} meeting${meetings.length > 1 ? "s" : ""}`;
    td.append(h("button", { type: "button", class: "day-jump", "aria-label": label, onclick: () => { state.view = "list"; draw(); scrollToEl(`d-${day}`); } },
      ...meetings.map((m) => h("span", { class: "dot", style: color(m.group) }))));
  }
  return td;
}

function openDetail(m) {
  const url = safeUrl(m.url), dlg = $("detail");
  dlg.style.cssText = color(m.group);
  dlg.replaceChildren(...[  // unlike h(), replaceChildren prints skipped parts as "false"
    h("h2", { id: "detail-title" }, m.title),
    h("p", { class: "when" }, `${fmt(m.date, { weekday: "long", month: "long", day: "numeric", year: "numeric" })} · ${timeText(m)}`),
    m.location && h("p", {}, m.location),
    m.description && h("p", { class: "muted" }, m.description),
    m.expected && h("p", { class: "muted" }, "This date is based on the group's usual schedule. Check the official page to confirm it."),
    h("div", { class: "actions" },
      url ? h("a", { href: url, target: "_blank", rel: "noopener" }, "Official page") : h("span"),
      h("button", { type: "button", onclick: () => dlg.close() }, "Close")),
  ].filter(Boolean));
  dlg.showModal();
}

// ── List ──────────────────────────────────────────────────────────────────────

function drawList() {
  const upcoming = shown().filter((m) => m.date >= TODAY);
  $("view").replaceChildren(...months().map((ym) => {
    const days = byDay(upcoming.filter((m) => m.date.startsWith(ym)));
    return h("section", { class: "month", id: `m-${ym}`, "data-month": ym }, h("h2", {}, monthName(ym)),
      ...(days.size ? [...days].map(drawDay)
        : [h("p", { class: "empty" }, ym === TODAY.slice(0, 7) ? "No more meetings listed this month." : "No meetings posted yet.")]));
  }));
}

function drawDay([day, meetings]) {
  const near = day === TODAY ? "Today" : day === addDays(TODAY, 1) ? "Tomorrow" : null;
  return h("div", { class: "day", id: `d-${day}` },
    h("h3", {}, fmt(day, { weekday: "short", month: "short", day: "numeric" }), near && h("span", {}, near)),
    h("ul", {}, ...meetings.map((m) => {
      const url = safeUrl(m.url);
      return h("li", { class: "item", style: color(m.group) },
        h("span", { class: "time" }, timeText(m)),
        h("div", {}, url ? h("a", { href: url, target: "_blank", rel: "noopener" }, m.title) : h("strong", {}, m.title),
          m.location && h("p", {}, m.location),
          m.expected && h("p", {}, h("span", { class: "tag" }, "Usual schedule, confirm first"))));
    })));
}

// ── Controls ──────────────────────────────────────────────────────────────────

function scrollToEl(id) {
  const el = $(id);
  if (el) el.scrollIntoView({ block: "start" });
}

function goTo(ym, refocus) {
  state.month = ym;
  if (state.view === "list") { scrollToEl(`m-${ym}`); markMonth(); return; }
  draw();
  if (refocus) {  // the arrows were just redrawn, so put keyboard focus back
    const btn = document.querySelector(`.cal-head button[aria-label="${refocus}"]:not(:disabled)`) || document.querySelector(".cal-head button:not(:disabled)");
    if (btn) btn.focus();
  }
}

function markMonth() {
  for (const b of $("months").children) {
    if (b.dataset.month === state.month) b.setAttribute("aria-current", "true");
    else b.removeAttribute("aria-current");
  }
}

function drawControls() {
  const upcoming = state.data.meetings.filter((m) => m.date >= TODAY);
  const filter = (value, label) => h("button", { type: "button", "data-group": value, onclick: () => { state.group = value; draw(); } },
    value && h("span", { class: "dot", style: color(value) }), label);
  $("filters").replaceChildren(filter("", "All meetings"), ...state.data.groups.map((g) => filter(g, g)));

  const quiet = state.data.groups.filter((g) => !upcoming.some((m) => m.group === g));
  $("none-posted").hidden = !quiet.length;
  $("none-posted").textContent = `No upcoming dates posted yet: ${quiet.join(", ")}.`;

  $("months").replaceChildren(...months().map((ym) =>
    h("button", { type: "button", "data-month": ym, "aria-label": monthName(ym), onclick: () => goTo(ym) }, monthName(ym, "short"))));
}

function drawNotices() {
  const when = (iso) => new Date(iso).toLocaleDateString("en-US", { timeZone: "America/Los_Angeles", month: "long", day: "numeric" });
  const notes = Object.values(state.data.stale || {}).map((s) => s.as_of
    ? `Couldn't check for updates from ${s.label}. Those meetings were last updated ${when(s.as_of)}.`
    : `Couldn't load meetings from ${s.label}, so they're missing from this calendar for now.`);
  if (Date.now() - new Date(state.data.updated) > 3 * 864e5) {
    notes.push(`This calendar hasn't updated since ${when(state.data.updated)}. Check official pages for changes.`);
  }
  $("notices").replaceChildren(...notes.map((n) => h("p", { class: "notice" }, n)));
  $("updated").textContent = `Updated ${when(state.data.updated)} · `;
}

function draw() {
  for (const b of $("filters").children) b.setAttribute("aria-pressed", String(b.dataset.group === state.group));
  for (const b of document.querySelectorAll("[data-view]")) b.setAttribute("aria-pressed", String(b.dataset.view === state.view));
  if (state.view === "list") drawList(); else drawMonth();
  markMonth();
}

for (const b of document.querySelectorAll("[data-view]")) {
  b.addEventListener("click", () => {
    if (!state.data || state.view === b.dataset.view) return;
    state.view = b.dataset.view;
    draw();
    if (state.view === "list" && state.month !== months()[0]) scrollToEl(`m-${state.month}`);
  });
}

// In the list, the highlighted month follows the scroll position.
addEventListener("scroll", () => {
  if (!state.data || state.view !== "list") return;
  const above = [...document.querySelectorAll(".month")].filter((s) => s.getBoundingClientRect().top < 120);
  const ym = above.length ? above[above.length - 1].dataset.month : months()[0];
  if (ym !== state.month) { state.month = ym; markMonth(); }
}, { passive: true });

$("detail").addEventListener("click", (e) => { if (e.target === e.currentTarget) e.currentTarget.close(); });

fetch("data/meetings.json", { cache: "no-cache" })
  .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
  .then((data) => {
    state.data = data;
    if (!months().length) throw new Error("data is out of date");
    drawNotices(); drawControls(); draw();
  })
  .catch((err) => {
    console.error(err);
    $("view").replaceChildren(h("p", { class: "empty" }, "The meeting list couldn't be loaded. Please try again in a few minutes."));
  });
