// Compatibility rules (spec 0010), the same evaluation as dotkit/rules.py. The words come
// from catalog.json (`rules.labels`, `rules.warns`); tests/rules_cases.json keeps the two
// implementations identical.

const label = (words, key, value) => (value ? (words.labels[key]?.[value] ?? "unknown") : "unknown");

/** Why `rule` doesn't fit, one reason per unmet requirement; empty when it fits. */
export function check(words, rule, facts, on) {
  const reasons = [];
  for (const [key, allowed] of Object.entries(rule.requires ?? {})) {
    const value = facts[key];
    if (!allowed.includes(value)) {
      const wanted = allowed.map((a) => label(words, key, a)).join(" or ");
      reasons.push(`Needs ${wanted} (this machine: ${label(words, key, value)})`);
    }
  }
  for (const other of rule.conflicts ?? []) {
    if (on.has(other)) reasons.push(`Can't be used together with ${other}`);
  }
  return reasons;
}

/** Allowed, but worth saying: e.g. less RAM than an app works well with. */
export function warnings(words, rule, facts) {
  const found = [];
  for (const [key, minimum] of Object.entries(rule.warns ?? {})) {
    const value = Number(facts[key] || 0);
    if (value < minimum) {
      found.push(`Works best with ${words.warns[key].replace("{n}", minimum)} or more (this machine: ${value} GB)`);
    }
  }
  return found;
}

/** Options `rule` needs that aren't on yet, in rule order. */
export const switchOn = (rule, on) => (rule.needs ?? []).filter((name) => !on.has(name));
