import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { buildLinux, buildWindows, defaults, visibleApps } from "./logic.js";

const catalog = JSON.parse(readFileSync(new URL("./catalog.json", import.meta.url)));
const names = (c) => visibleApps(catalog, c).map((a) => a.name);

test("a server never offers desktop apps", () => {
  const apps = names({ ...defaults(), role: "server" });
  assert.ok(!apps.includes("brave") && !apps.includes("vscode"));
  assert.ok(apps.includes("timeshift"));
});

test("heavy and gpu apps follow their switches", () => {
  assert.ok(names(defaults()).includes("jan"));
  assert.ok(!names({ ...defaults(), heavy: false }).includes("jan"));
  assert.ok(!names({ ...defaults(), gpu: false }).includes("nvtop"));
});

test("persona apps appear only with their persona", () => {
  assert.ok(!names(defaults()).includes("claude-code"));
  const withNode = names({ ...defaults(), personas: ["node"] });
  assert.ok(withNode.includes("claude-code"));
});

test("a persona that needs docker turns docker apps on", () => {
  const c = { ...defaults(), docker: false, personas: ["node"] };
  assert.ok(catalog.linux.personas.node.docker);
  assert.ok(names(c).includes("lazydocker"));
});

test("linux command carries every answer", () => {
  const c = { ...defaults(), role: "server", personas: ["node", "python"], gpu: false, skip: ["timeshift"] };
  assert.equal(
    buildLinux(catalog, c),
    "curl -fsSL https://dot.kamal.sh | bash -s -- --role server --personas node,python --docker --no-gpu --heavy --harden none --skip-apps timeshift",
  );
  assert.ok(buildLinux(catalog, c, { plan: true }).includes("-- plan --role server"));
});

test("only catalogue names reach a command", () => {
  const c = { ...defaults(), personas: ["node; rm -rf ~", "$(evil)"], skip: ["x y", "../etc"], harden: "x;y" };
  const cmd = buildLinux(catalog, c);
  assert.ok(cmd.includes("--personas none") && !cmd.includes("skip-apps") && cmd.endsWith("--harden none"));
  assert.ok(buildWindows(catalog, ["node;x", "$(y)"]).endsWith("-Persona none"));
});

test("skipping an app that is not offered is dropped", () => {
  const c = { ...defaults(), role: "server", skip: ["brave"] };
  assert.ok(!buildLinux(catalog, c).includes("skip-apps"));
});

test("windows command", () => {
  assert.equal(buildWindows(catalog, []), "& ([scriptblock]::Create((irm https://dot.kamal.sh/windows))) -Persona none");
  assert.equal(
    buildWindows(catalog, ["python", "node", "nope"], { plan: true }),
    "& ([scriptblock]::Create((irm https://dot.kamal.sh/windows))) -Persona python,node -ListPackages",
  );
});

import { customized, fromPreset, presetsFor } from "./logic.js";

test("a preset fills the answers; what it leaves open keeps the defaults", () => {
  const c = fromPreset(catalog, "fullstack-developer");
  assert.equal(c.preset, "fullstack-developer");
  assert.deepEqual(c.personas, ["node", "python"]);
  assert.equal(c.heavy, false);
  assert.equal(c.harden, "none"); // not in the preset: the default
  assert.deepEqual(fromPreset(catalog, "nope"), defaults());
});

test("a preset command is --preset plus only the flags that differ", () => {
  const base = fromPreset(catalog, "fullstack-developer");
  assert.equal(buildLinux(catalog, base), "curl -fsSL https://dot.kamal.sh | bash -s -- --preset fullstack-developer");
  const changed = { ...base, personas: ["node", "python", "k8s"], gpu: true };
  assert.equal(
    buildLinux(catalog, changed),
    "curl -fsSL https://dot.kamal.sh | bash -s -- --preset fullstack-developer --personas node,python,k8s --gpu",
  );
  assert.ok(buildLinux(catalog, base, { plan: true }).includes("-- plan --preset fullstack-developer"));
});

test("the order of personas does not count as a change", () => {
  const base = fromPreset(catalog, "fullstack-developer");
  assert.ok(!buildLinux(catalog, { ...base, personas: ["python", "node"] }).includes("--personas"));
});

test("a preset's skipped apps are not repeated, a newly skipped app is added", () => {
  const base = fromPreset(catalog, "ai-engineer");
  assert.ok(!buildLinux(catalog, base).includes("--skip-apps"));
  const c = { ...base, skip: [...base.skip, "zed"] };
  assert.ok(buildLinux(catalog, c).endsWith("--skip-apps openrgb,whatsie,todoist,zed"));
});

test("customized is false for a preset's own answers and true after a change", () => {
  const base = fromPreset(catalog, "ai-engineer");
  assert.equal(customized(catalog, base), false);
  assert.equal(customized(catalog, { ...base, docker: !base.docker }), true);
});

test("no preset keeps the full command", () => {
  assert.ok(buildLinux(catalog, defaults()).includes("--role desktop --personas none"));
});

test("an unknown or hostile preset name never reaches a command", () => {
  const cmd = buildLinux(catalog, { ...defaults(), preset: "x; rm -rf ~" });
  assert.ok(!cmd.includes("--preset") && cmd.includes("--role desktop"));
});

test("presets are listed per OS", () => {
  assert.ok(presetsFor(catalog, "linux").includes("minimal-server"));
  assert.ok(!presetsFor(catalog, "windows").includes("minimal-server"));
  assert.ok(presetsFor(catalog, "windows").includes("kamal"));
});

test("windows preset command carries -Preset and a -Persona only when changed", () => {
  const same = buildWindows(catalog, ["node", "python"], { preset: "fullstack-developer" });
  assert.equal(same, "& ([scriptblock]::Create((irm https://dot.kamal.sh/windows))) -Preset fullstack-developer");
  const more = buildWindows(catalog, ["node", "python", "k8s"], { preset: "fullstack-developer" });
  assert.ok(more.endsWith("-Preset fullstack-developer -Persona node,python,k8s"));
  assert.ok(!buildWindows(catalog, [], { preset: "minimal-server" }).includes("-Preset")); // no Windows support
});

const read = (f) => readFileSync(new URL(f, import.meta.url), "utf8");

test("the page makes no outside requests and has no inline script or style (CSP: 'self' only)", () => {
  const html = read("./index.html");
  const css = read("./style.css");
  const js = read("./app.js");
  assert.ok(!/<(script|link|img|iframe)[^>]+(src|href)=["']https?:/i.test(html), "no outside src/href on a loaded tag");
  assert.ok(!/url\(\s*["']?https?:/i.test(css) && !/@import/.test(css));
  assert.ok(!/<script(?![^>]*\bsrc=)[^>]*>/i.test(html) && !/<style/i.test(html) && !/\sstyle=/.test(html));
  assert.ok(!/\bon[a-z]+=/i.test(html.replace(/<noscript>[\s\S]*?<\/noscript>/, "")), "no inline handlers");
  assert.ok(!/fetch\(\s*["']https?:/.test(js) && !/XMLHttpRequest|sendBeacon|WebSocket/.test(js));
});

test("the page has a no-JS fallback, both themes and reduced motion", () => {
  assert.match(read("./index.html"), /<noscript>[\s\S]*curl -fsSL https:\/\/dot\.kamal\.sh \| bash/);
  const css = read("./style.css");
  assert.match(css, /prefers-color-scheme: light/);
  assert.match(css, /prefers-reduced-motion: reduce/);
});

test("no click-only elements: every control is a native input or button", () => {
  assert.ok(!/el\("(div|span|li)"[^)]*onclick/.test(read("./app.js")));
});

test("the distro picker filters apps by family; no family lists them all", () => {
  const fedora = visibleApps(catalog, defaults(), "fedora").map((a) => a.name);
  const debian = visibleApps(catalog, defaults(), "debian").map((a) => a.name);
  assert.ok(fedora.includes("snapper") && !fedora.includes("timeshift"));
  assert.ok(debian.includes("timeshift") && !debian.includes("snapper"));
  const all = names(defaults());
  assert.ok(all.includes("timeshift") && all.includes("snapper"));
});

test("the command ignores the distro picker: a skipped Debian-only app stays skipped", () => {
  const c = { ...defaults(), skip: ["timeshift"] };
  assert.ok(buildLinux(catalog, c).includes("--skip-apps timeshift"));
  assert.equal(buildLinux.length, 2); // (catalog, c, options): no family argument
});
