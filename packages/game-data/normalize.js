// Foxhole Hub game-data normalization (ES module, no dependencies, no eval).
// Mirrors normalize.py. Pass in the parsed aliases.json / regions.json; this module does no I/O.

const CRATE_SUFFIX_RE = /[（(](?:箱装|crate)[）)]\s*$/i;
const ICON_SUFFIX_RE = /[（(]箱装[）)]\s*$/;
export const CRATE_SUFFIX = "（箱装）";

/** Lower-case and fold curly quotes to straight ones. */
export function foldName(s) {
  return String(s).toLowerCase().replace(/[“”]/g, '"').replace(/[‘’]/g, "'");
}

/** Normalised lookup key: drop one trailing crate suffix, trim, lower-case, fold quotes. */
export function normItemName(name) {
  return foldName(String(name || "").replace(CRATE_SUFFIX_RE, "").trim());
}

/** True when the name ends with a crate suffix: (Crate) / (crate) / （箱装） / (箱装). */
export function isCrateName(name) {
  return CRATE_SUFFIX_RE.test(String(name == null ? "" : name).trim());
}

/**
 * @param {{aliases: Object<string,string>, display: Object<string,string>,
 *          display_exact: Object<string,string>, icons: Object<string,string>}} data aliases.json
 */
export function createItemNormalizer(data) {
  const aliases = data.aliases || {};
  const display = data.display || {};
  const exact = data.display_exact || {};
  const icons = data.icons || {};
  const has = (o, k) => Object.prototype.hasOwnProperty.call(o, k);

  /** Tool display name; crate variants get the "（箱装）" suffix. Unknown names are returned trimmed. */
  function canonItemName(name) {
    const raw = String(name == null ? "" : name).trim();
    if (!raw) return raw;
    const crate = CRATE_SUFFIX_RE.test(raw);
    const base = crate ? raw.replace(CRATE_SUFFIX_RE, "").trim() : raw;
    const key = foldName(base);
    const out = (has(display, key) && display[key]) || (has(exact, base) && exact[base]) || null;
    return (out || base) + (crate ? CRATE_SUFFIX : "");
  }

  /** Stable item id (game code, or canonical Chinese name for code-less items), or null. */
  function itemId(name) {
    const k = normItemName(name);
    return has(aliases, k) ? aliases[k] : null;
  }

  /** Icon path relative to the package root, or null. Same lookup as the legacy itemIcon(). */
  function itemIcon(name) {
    const s = String(name || "");
    const k = foldName(s.replace(ICON_SUFFIX_RE, "").trim());
    const k2 = s.trim().toLowerCase();
    return (has(icons, k) && icons[k]) || (has(icons, k2) && icons[k2]) || null;
  }

  return { normItemName, canonItemName, itemId, itemIcon, isCrateName };
}

/** Loose region key: strip accents, lower-case, drop whitespace/apostrophes/dashes and a leading "the". */
export function regionLoose(s) {
  let t = String(s == null ? "" : s);
  t = t.normalize("NFD").replace(/[̀-ͯ]/g, "");
  return t.toLowerCase().replace(/[\s'’\-–—]/g, "").replace(/^the/, "");
}

/** @param {{names: Object<string,string>, loose: Object<string,string>}} data regions.json */
export function createRegionNormalizer(data) {
  const loose = data.loose || {};
  function canonRegion(name) {
    const s = String(name == null ? "" : name).trim();
    if (!s) return s;
    const k = regionLoose(s);
    return Object.prototype.hasOwnProperty.call(loose, k) ? loose[k] : s;
  }
  return { canonRegion, regionLoose };
}

/** Tiny consistency check against aliases.json (and optionally regions.json). Returns failures. */
export function selfCheck(aliasesData, regionsData) {
  const n = createItemNormalizer(aliasesData);
  const fails = [];
  for (const [alias, id] of Object.entries(aliasesData.aliases || {})) {
    if (n.itemId(alias) !== id) fails.push(`itemId(${alias})`);
    if (n.itemId(alias + " (Crate)") !== id) fails.push(`itemId(${alias} (Crate))`);
  }
  for (const [key, name] of Object.entries(aliasesData.display || {})) {
    if (n.canonItemName(key) !== name) fails.push(`canonItemName(${key})`);
    if (n.canonItemName(key + "（箱装）") !== name + CRATE_SUFFIX) fails.push(`canonItemName(${key}（箱装）)`);
  }
  for (const [key, name] of Object.entries(aliasesData.display_exact || {})) {
    if (n.canonItemName(key) !== name) fails.push(`canonItemName(${key})`);
  }
  if (regionsData) {
    const r = createRegionNormalizer(regionsData);
    for (const [id, name] of Object.entries(regionsData.names || {})) {
      if (r.canonRegion(id) !== name || r.canonRegion(name) !== name) fails.push(`canonRegion(${id})`);
    }
  }
  return fails;
}
