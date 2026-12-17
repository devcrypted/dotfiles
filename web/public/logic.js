// Pure functions behind the configurator: no DOM, so `node --test web/` can run them.
// Only names found in the catalogue ever reach a command, so there is nothing to inject.

export const BASE_URL = "https://dot.kamal.sh";
const NAME = /^[a-z0-9][a-z0-9_-]*$/;

export const defaults = () => ({
  role: "desktop",
  personas: [],
  docker: true,
  gpu: true,
  heavy: true,
  harden: "none",
  skip: [],
});

/** Preset names that suit an installer ("linux" or "windows"), in the catalogue's order. */
export const presetsFor = (catalog, os) =>
  Object.entries(catalog.presets ?? {})
    .filter(([name, p]) => NAME.test(name) && p.os.includes(os))
    .map(([name]) => name);

/** The answers a preset gives; anything it leaves open keeps the default. */
export function fromPreset(catalog, name) {
  const p = NAME.test(name) ? catalog.presets?.[name] : undefined;
  if (!p) return defaults();
  const { role, personas, docker, gpu, heavy, harden, skip_apps: skip } = p.profile;
  const given = { role, personas, docker, gpu, heavy, harden, skip };
  const picked = Object.fromEntries(Object.entries(given).filter(([, v]) => v !== undefined));
  return { ...defaults(), ...picked, preset: name };
}

const same = (a, b) => a.length === b.length && a.every((x) => b.includes(x));

/** True when the answers differ from the preset they started from. */
export function customized(catalog, c) {
  if (!c.preset) return false;
  const base = fromPreset(catalog, c.preset);
  return ["role", "docker", "gpu", "heavy", "harden"].some((k) => c[k] !== base[k]) ||
    !same(c.personas, base.personas) || !same(c.skip, base.skip);
}

const known = (names, catalog) => names.filter((n) => NAME.test(n) && n in catalog);

/** Docker is installed when asked for or when a chosen persona needs it. */
export function dockerOn(catalog, c) {
  const personas = known(c.personas, catalog.linux.personas);
  return c.docker || personas.some((p) => catalog.linux.personas[p].docker);
}

/** The apps this machine would get before any are switched off: the installer's `when` rule.
 * `family` ("debian" | "fedora") keeps only apps that family can install; the page uses it to
 * show one distro's list. Commands never pass it: the installer detects the distro itself. */
export function visibleApps(catalog, c, family = "") {
  const personas = known(c.personas, catalog.linux.personas);
  const listed = new Set(personas.flatMap((p) => catalog.linux.personas[p].apps));
  const holds = {
    desktop: c.role === "desktop",
    server: c.role === "server",
    heavy: c.heavy,
    docker: dockerOn(catalog, c),
    gpu: c.gpu,
  };
  return Object.entries(catalog.linux.apps)
    .filter(([name, app]) => app.when.every((w) => (w === "persona" ? listed.has(name) : holds[w])))
    .filter(([, app]) => !family || !app.families || app.families.includes(family))
    .map(([name, app]) => ({ name, ...app }));
}

export function buildLinux(catalog, c, { plan = false, base = BASE_URL } = {}) {
  const personas = known(c.personas, catalog.linux.personas);
  const visible = new Set(visibleApps(catalog, c).map((a) => a.name));
  const skip = known(c.skip, catalog.linux.apps).filter((n) => visible.has(n));
  const harden = catalog.linux.harden.includes(c.harden) ? c.harden : "none";
  const role = c.role === "server" ? "server" : "desktop";
  const start = plan ? ["plan"] : [];
  const from = presetsFor(catalog, "linux").includes(c.preset) ? fromPreset(catalog, c.preset) : null;
  let args;
  if (from) {
    // Only what differs from the preset: the preset supplies the rest, and keeps improving.
    const b = (key, on, off) => (c[key] === from[key] ? [] : [c[key] ? on : off]);
    const baseSkip = known(from.skip, catalog.linux.apps);
    args = [
      "--preset",
      c.preset,
      ...(role === from.role ? [] : ["--role", role]),
      ...(same(personas, known(from.personas, catalog.linux.personas))
        ? []
        : ["--personas", personas.length ? personas.join(",") : "none"]),
      ...b("docker", "--docker", "--no-docker"),
      ...b("gpu", "--gpu", "--no-gpu"),
      ...b("heavy", "--heavy", "--no-heavy"),
      ...(harden === from.harden ? [] : ["--harden", harden]),
      ...(same(skip, baseSkip) ? [] : ["--skip-apps", skip.length ? skip.join(",") : "none"]),
    ];
  } else {
    args = [
      "--role",
      role,
      "--personas",
      personas.length ? personas.join(",") : "none",
      c.docker ? "--docker" : "--no-docker",
      c.gpu ? "--gpu" : "--no-gpu",
      c.heavy ? "--heavy" : "--no-heavy",
      "--harden",
      harden,
      ...(skip.length ? ["--skip-apps", skip.join(",")] : []),
    ];
  }
  return `curl -fsSL ${base} | bash -s -- ${[...start, ...args].join(" ")}`;
}

export function buildWindows(catalog, personas, { plan = false, base = BASE_URL, preset = "" } = {}) {
  const chosen = known(personas, catalog.windows.personas);
  const usable = presetsFor(catalog, "windows").includes(preset);
  const wanted = usable ? catalog.presets[preset].windows : [];
  const args = usable
    ? ["-Preset", preset, ...(same(chosen, wanted) ? [] : ["-Persona", chosen.length ? chosen.join(",") : "none"])]
    : ["-Persona", chosen.length ? chosen.join(",") : "none"];
  return `& ([scriptblock]::Create((irm ${base}/windows))) ${[...args, ...(plan ? ["-ListPackages"] : [])].join(" ")}`;
}
