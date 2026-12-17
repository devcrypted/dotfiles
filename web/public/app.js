import { buildLinux, buildWindows, customized, defaults, dockerOn, fromPreset, presetsFor, visibleApps } from "./logic.js";

const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...kids) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...kids);
  return node;
};

const EMPTY = "";
const state = { os: "linux", plan: false, family: "debian", linux: defaults(), windows: { preset: EMPTY, personas: [] } };
let catalog;
let command = "";

const ROLES = [["desktop", "Desktop"], ["server", "Server"]];
const HARDEN = [["none", "Off"], ["standard", "Standard"], ["aggressive", "Aggressive"]];
const FAMILIES = [["debian", "Debian · Ubuntu · Mint"], ["fedora", "Fedora"]];

/** What to do with the command, per OS: [lead, rest] for each step. */
const HOWTO = {
  linux: [
    ["Preview.", "Tick Preview only: it lists every change and makes none."],
    ["Run it", "in a terminal as your normal user, not with sudo. It asks for your password when needed, then your git name and email."],
    ["Rerun anytime.", "Your choices stay in profile.yaml, and a second run changes only what differs."],
  ],
  windows: [
    ["Preview.", "Tick Preview only to list the packages without installing anything."],
    ["Open PowerShell as Administrator,", "paste the command and press Enter."],
    ["Answer the questions,", "restart when it asks, and rerun anytime to add or update."],
  ],
};
const sameSet = (a, b) => a.length === b.length && a.every((x) => b.includes(x));

/** Native radios: arrow keys, one tab stop and screen-reader semantics come for free. */
function radios(host, name, options, value, onPick) {
  host.setAttribute("role", "radiogroup");
  host.replaceChildren(
    ...options.map(([val, text]) => {
      const input = el("input", { type: "radio", name, value: val, checked: val === value });
      input.dataset.key = `${name}:${val}`;
      input.onchange = () => onPick(val);
      return el("label", {}, input, el("span", { textContent: text }));
    }),
  );
}

function presetCards(os, selected, onPick) {
  const names = presetsFor(catalog, os);
  const cards = [[EMPTY, "start empty", "Answer every choice yourself.", []], ...names.map((n) => {
    const p = catalog.presets[n];
    return [n, n, p.about, os === "windows" ? p.windows : (p.profile.personas ?? [])];
  })];
  $("presets").setAttribute("role", "radiogroup");
  $("presets").setAttribute("aria-label", "Preset");
  $("presets").replaceChildren(
    ...cards.map(([value, title, about, tags]) => {
      const input = el("input", { type: "radio", name: `preset-${os}`, value, checked: value === selected });
      input.dataset.key = `preset:${value}`;
      input.onchange = () => onPick(value);
      const body = el("span", { className: "preset-body" }, el("b", { textContent: title }), el("span", { textContent: about }),
        el("span", { className: "tags" }, ...tags.map((t) => el("span", { className: "tag", textContent: t }))));
      return el("label", { className: "preset" }, input, body);
    }),
  );
}

function chips(host, personas, selected, onToggle, dockerNote, key) {
  host.replaceChildren(
    ...Object.entries(personas).map(([name, p]) => {
      const input = el("input", { type: "checkbox", checked: selected.includes(name) });
      input.dataset.key = `${key}:${name}`;
      input.onchange = () => onToggle(name, input.checked);
      const tag = dockerNote && p.docker ? el("span", { className: "tag", textContent: "docker" }) : "";
      return el("label", { className: "chip" }, input, el("span", { className: "chip-body" }, el("b", { textContent: name }), el("small", { textContent: p.about }), tag));
    }),
  );
}

function renderLinux() {
  const c = state.linux;
  const pick = (patch) => { Object.assign(c, patch); render(); };
  presetCards("linux", c.preset ?? EMPTY, (name) => {
    state.linux = name ? fromPreset(catalog, name) : defaults();
    render();
  });
  radios($("role"), "role", ROLES, c.role, (v) => pick({ role: v, ...(v === "server" ? { heavy: false } : {}) }));
  radios($("harden"), "harden", HARDEN, c.harden, (v) => pick({ harden: v }));

  const forced = dockerOn(catalog, { ...c, docker: false }) && !c.docker;
  const rows = [
    ["docker", "Docker", forced ? "Needed by a toolset you picked" : "Engine and Compose"],
    ["gpu", "NVIDIA GPU", "Driver and CUDA, only if a card is found"],
    ["heavy", "Heavy apps", "Large downloads; best with 8 GB+ RAM"],
  ];
  $("switches").replaceChildren(
    ...rows.map(([key, title, sub]) => {
      const on = key === "docker" ? dockerOn(catalog, c) : c[key];
      const input = el("input", { type: "checkbox", checked: on, disabled: key === "docker" && forced });
      input.dataset.key = `switch:${key}`;
      input.setAttribute("role", "switch");
      input.onchange = () => pick({ [key]: input.checked });
      return el("label", { className: "switch" }, el("span", { className: "switch-text" }, el("b", { textContent: title }), el("small", { textContent: sub })), input, el("i", { className: "track", ariaHidden: "true" }));
    }),
  );

  chips($("personas-linux"), catalog.linux.personas, c.personas, (name, on) => {
    pick({ personas: on ? [...c.personas, name] : c.personas.filter((n) => n !== name) });
  }, true, "persona");

  radios($("family"), "family", FAMILIES, state.family, (v) => { state.family = v; render(); });
  const apps = visibleApps(catalog, c, state.family);
  $("app-count").textContent = `${apps.filter((a) => !c.skip.includes(a.name)).length} of ${apps.length}`;
  $("apps").replaceChildren(
    ...apps.map((a) => {
      const input = el("input", { type: "checkbox", checked: !c.skip.includes(a.name) });
      input.dataset.key = `app:${a.name}`;
      input.onchange = () => pick({ skip: input.checked ? c.skip.filter((n) => n !== a.name) : [...c.skip, a.name] });
      const tags = a.when.filter((w) => ["desktop", "heavy", "gpu", "docker"].includes(w)).map((w) => el("span", { className: "tag", textContent: w }));
      return el("li", {}, el("label", { className: "app" }, input, el("span", { className: "box", ariaHidden: "true" }), el("span", { className: "app-body" }, el("b", { textContent: a.name }), el("small", { textContent: a.about })), el("span", { className: "tags" }, ...tags)));
    }),
  );
}

function renderWindows() {
  const w = state.windows;
  presetCards("windows", w.preset, (name) => {
    state.windows = { preset: name, personas: name ? [...catalog.presets[name].windows] : [] };
    render();
  });
  chips($("personas-windows"), catalog.windows.personas, w.personas, (name, on) => {
    w.personas = on ? [...w.personas, name] : w.personas.filter((n) => n !== name);
    render();
  }, false, "wpersona");
}

const TAKES_VALUE = new Set(["--preset", "--role", "--personas", "--harden", "--skip-apps", "-Preset", "-Persona"]);

/** Colour the command by role; the text itself (what is copied) is untouched. */
function paint(host, text) {
  let value = false;
  const parts = text.split(" ").map((token, i) => {
    const flag = /^--?[A-Za-z]/.test(token);
    const cls = i === 0 ? "c" : flag ? "f" : value ? "v" : "p";
    value = TAKES_VALUE.has(token);
    return [cls, token];
  });
  host.replaceChildren(...parts.flatMap(([cls, token], i) => [i ? " " : "", el("span", { className: cls, textContent: token })]));
}

function render() {
  const keep = document.activeElement?.dataset?.key;
  const linux = state.os === "linux";
  for (const os of ["linux", "windows"]) {
    $(`tab-${os}`).setAttribute("aria-selected", String(state.os === os));
    $(`tab-${os}`).tabIndex = state.os === os ? 0 : -1;
    $(`panel-${os}`).hidden = state.os !== os;
  }
  $("shell-name").textContent = linux ? "bash" : "powershell";
  let changed = false;
  if (linux) {
    renderLinux();
    const c = state.linux;
    command = buildLinux(catalog, c, { plan: state.plan });
    changed = customized(catalog, c);
    const apps = visibleApps(catalog, c, state.family).filter((a) => !c.skip.includes(a.name)).length;
    $("summary").textContent = `${c.preset || "custom"} · ${c.role} · ${c.personas.length || "no"} toolset${c.personas.length === 1 ? "" : "s"} · ${apps} apps`;
  } else {
    renderWindows();
    const w = state.windows;
    command = buildWindows(catalog, w.personas, { plan: state.plan, preset: w.preset });
    changed = Boolean(w.preset) && !sameSet(w.personas, catalog.presets[w.preset].windows);
    $("summary").textContent = `${w.preset || "custom"} · ${w.personas.length || "no"} toolset${w.personas.length === 1 ? "" : "s"} on top of the base apps`;
  }
  $("howto").replaceChildren(...HOWTO[state.os].map(([lead, rest]) => el("li", {}, el("b", { textContent: lead }), ` ${rest}`)));
  $("badge").hidden = !changed;
  $("preset-state").textContent = changed ? "customized" : "";
  paint($("cmd"), command);
  if (keep) document.querySelector(`[data-key="${CSS.escape(keep)}"]`)?.focus({ preventScroll: true });
}

async function copy() {
  const btn = $("copy");
  try {
    await navigator.clipboard.writeText(command);
  } catch {
    const range = document.createRange();
    range.selectNodeContents($("cmd"));
    const sel = getSelection();
    sel.removeAllRanges();
    sel.addRange(range);
    document.execCommand("copy");
  }
  btn.textContent = "Copied ✓";
  btn.classList.add("done");
  setTimeout(() => { btn.textContent = "Copy command"; btn.classList.remove("done"); }, 1800);
}

async function main() {
  try {
    catalog = await (await fetch("catalog.json")).json();
  } catch {
    $("cmd").textContent = "Could not load the catalogue. Reload, or use: curl -fsSL https://dot.kamal.sh | bash";
    return;
  }
  // Start from a ready-made preset: most people want one of them.
  const first = presetsFor(catalog, "linux").includes("fullstack-developer") ? "fullstack-developer" : EMPTY;
  if (first) state.linux = fromPreset(catalog, first);
  for (const os of ["linux", "windows"]) {
    $(`tab-${os}`).onclick = () => { state.os = os; render(); };
  }
  document.querySelector(".tabs").onkeydown = (e) => {
    if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
      state.os = state.os === "linux" ? "windows" : "linux";
      render();
      $(`tab-${state.os}`).focus();
    }
  };
  $("plan").onchange = (e) => { state.plan = e.target.checked; render(); };
  $("copy").onclick = copy;
  render();
}

main();
