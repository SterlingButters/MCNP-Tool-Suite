// Derive the MCNP card catalogue from the TextMate grammar.
//
// The TextMate repository is organised as
//   data_cards -> section (5.5_geometry ... miscellaneous) -> card rule -> sub-rules
// so each section gives a category, each card rule gives mnemonics (group 1),
// and the nested rules give that card's keywords and enum-like values.

import {captureGroups, wordsOf, alternatives, expand} from "./regex-words.mjs"

export const SECTIONS = {
  "5.5_geometry": "geometry",
  "5.6_material": "material",
  "5.7_physics": "physics",
  "5.8_source": "source",
  "5.9_tally": "tally",
  "5.10_perturbation": "perturbation",
  "5.11_mesh_tally": "mesh",
  "5.12_variance_reduction": "variance",
  "5.13_control": "control",
  "miscellaneous": "misc",
}

// Rules that exist in the grammar but are not included by any section.
const ORPHANS = {PIKMT: "variance", DISABLE: "control"}

const strip = re => re.replace(/^\(\?i\)/, "").replace(/^\^\\s\{0,4\}/, "")

/** Card mnemonics are group 1; numeric suffixes (\d+) belong to the id, not the name. */
const nameWords = src => wordsOf(src.replace(/\\d[+*]/g, ""))

function addTo(map, key, values) {
  const set = map.get(key) ?? new Set()
  for (const v of values) set.add(v)
  map.set(key, set)
}

export function buildCatalog(tm) {
  const repo = tm.repository
  const cards = {}            // id -> {category, keys:{k:{enum?}}, flags:[]}
  const unresolved = new Set(), unparsed = []
  const allEnums = new Set(), allKeys = new Set()

  const card = (id, category) => (cards[id] ??= {category, keys: {}, flags: []})

  /** Collect keywords / enums / flags from a nested rule into the given card ids. */
  function absorb(rule, ids, depth = 0) {
    if (!rule || depth > 3) return
    for (const p of rule.patterns ?? []) {
      if (!p.include) { absorb(p, ids, depth + 1); continue }
      const target = repo[p.include.slice(1)]
      if (!target) { unresolved.add(p.include); continue }
      absorb(target, ids, depth + 1)
    }
    const re = typeof rule.match === "string" ? strip(rule.match) : null
    if (!re) return
    const groups = captureGroups(re)
    const caps = rule.captures ?? {}
    const keyWords = new Set(), enumWords = new Set(), flagWords = new Set()

    for (const [idx, {name = ""}] of Object.entries(caps)) {
      const src = groups[Number(idx)]
      if (!src) continue
      if (name.startsWith("variable")) wordsOf(src).forEach(w => keyWords.add(w))
      else if (name.startsWith("constant.language") && !name.includes("zaidlib")) wordsOf(src).forEach(w => enumWords.add(w))
    }
    if (rule.name) {
      const src = groups.length > 1 ? groups[1] : re
      if (rule.name.startsWith("variable")) wordsOf(src).forEach(w => keyWords.add(w))
      else if (rule.name.startsWith("constant.language") && !rule.name.includes("zaidlib")) wordsOf(src).forEach(w => flagWords.add(w))
    }
    for (const id of ids) {
      const c = card(id, cards[id]?.category)
      for (const k of keyWords) {
        c.keys[k] ??= {}
        if (enumWords.size) c.keys[k].enum = [...new Set([...(c.keys[k].enum ?? []), ...enumWords])]
      }
      // enum words with no key in the same match are positional flags (e.g. `t`, `nt`, `no`)
      if (!keyWords.size) for (const w of enumWords) if (!c.flags.includes(w)) c.flags.push(w)
      for (const w of flagWords) if (!c.flags.includes(w)) c.flags.push(w)
    }
    keyWords.forEach(w => allKeys.add(w))
    enumWords.forEach(w => allEnums.add(w))
    flagWords.forEach(w => allEnums.add(w))
  }

  function cardRule(rule, category, label) {
    const raw = rule.begin ?? rule.match
    if (typeof raw !== "string") return
    const groups = captureGroups(strip(raw))
    const names = groups[1] ? nameWords(groups[1]) : []
    if (!names.length) { unparsed.push(label); return }
    for (const n of names) card(n, category).category = category
    // beginCaptures / captures that are enum-like (e.g. `si` -> h a l s, `ksen` -> xs)
    const caps = rule.beginCaptures ?? rule.captures ?? {}
    for (const [idx, {name = ""}] of Object.entries(caps)) {
      if (Number(idx) < 2 || !name.startsWith("constant.language")) continue
      const src = groups[Number(idx)]
      if (!src) continue
      for (const w of wordsOf(src)) { for (const n of names) if (!cards[n].flags.includes(w)) cards[n].flags.push(w); allEnums.add(w) }
    }
    if (rule.begin) absorb(rule, names)
  }

  for (const [section, category] of Object.entries(SECTIONS)) {
    for (const p of repo[section]?.patterns ?? []) {
      const key = p.include.slice(1)
      if (!repo[key]) { unresolved.add(p.include); continue }
      cardRule(repo[key], category, key)
    }
  }
  for (const [key, category] of Object.entries(ORPHANS)) if (repo[key]) cardRule(repo[key], category, key)

  // ---- cells and surfaces ---------------------------------------------------
  const cellKeys = nameWords(captureGroups(strip(repo.cell_keywords.match))[1])
  const surfaceTypes = {}
  for (const [rule, kind] of [["surface_core", "quadric"], ["surface_macrobody", "macrobody"]]) {
    for (const w of wordsOf(captureGroups(strip(repo[rule].match))[1], {slash: true})) surfaceTypes[w] = kind
  }

  // Words that are keywords somewhere are never highlighted as enum values.
  const enumValues = [...allEnums].filter(w => w.length > 1 && !allKeys.has(w) && !(w in surfaceTypes) && w !== "like" && w !== "but").sort()

  return {cards, cellKeys, surfaceTypes, enumValues, unresolved: [...unresolved], unparsed}
}
