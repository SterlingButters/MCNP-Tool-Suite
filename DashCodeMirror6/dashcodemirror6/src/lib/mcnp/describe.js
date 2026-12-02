// Hover documentation: "what is the thing under the cursor?"
// Pure functions of (text, pos); no CodeMirror imports, so they run under Node.
//
//   describeAt(text, pos) -> {from, to, heading, sub, body: string[]} | null

import {CARDS} from "./catalog.generated.js"
import {SURFACE_TYPES} from "./vocab.js"
import {SNIPPETS} from "./snippets.generated.js"
import {
  PARTICLES, CELL_KEY_DOCS, SURFACE_DOCS, SURFACE_PARAMS, CATEGORY_LABEL,
  ELEMENTS, LIBRARY_CLASSES, SHORTHAND,
} from "./catalog.extra.js"
import {scanDeck, lineIndexAt, isCommentCard, stripInline, isBlank} from "./scan.js"
import {cardIdOf} from "./context.js"
import {cardInfo} from "./suggest.js"

// ---------------------------------------------------------------------------
// card tokens and keyword occurrences, with document offsets

/** Whitespace-separated tokens of a card (comments and '&' removed). */
export function cardTokens(scan, card) {
  const out = []
  for (let i = card.startLine; i <= card.endLine; i++) {
    const ln = scan.lines[i]
    if (isCommentCard(ln.text)) continue
    const clean = stripInline(ln.text).replace(/&[ \t]*$/, m => " ".repeat(m.length))
    const re = /\S+/g
    let m
    while ((m = re.exec(clean))) {
      out.push({text: m[0], from: ln.from + m.index, to: ln.from + m.index + m[0].length, line: i})
    }
  }
  return out
}

/** `key=`, `imp:n=`, `erg =` occurrences in a card. */
export function keyOccurrences(scan, card) {
  const occ = []
  for (let i = card.startLine; i <= card.endLine; i++) {
    const ln = scan.lines[i]
    if (isCommentCard(ln.text)) continue
    const clean = stripInline(ln.text)
    const re = /([A-Za-z_][A-Za-z0-9_]*)(?::([A-Za-z,]*))?[ \t]*=/g
    let m
    while ((m = re.exec(clean))) {
      const from = ln.from + m.index
      occ.push({key: m[1].toLowerCase(), particles: m[2] || "", from, keyEnd: from + m[1].length, end: from + m[0].length})
    }
  }
  return occ
}

// ---------------------------------------------------------------------------
// data-entry shorthand: 3J 4R 2I 2M J R I

const SHORT_RE = /^([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)?(ilog|r|i|m|j)$/i

/** `4R` -> {kind:"r", n:4, count:4}; the number of argument slots the entry fills. */
export function shorthandOf(text) {
  const m = SHORT_RE.exec(text)
  if (!m) return null
  const kind = m[2].toLowerCase()
  const n = m[1] ? Number(m[1]) : 1
  return {kind, n, count: kind === "m" ? 1 : Math.max(1, Math.round(n))}
}

/** 1-based argument slot of tokens[idx], counting shorthand from tokens[start]. */
export function slotOf(tokens, idx, start = 1) {
  let slot = 1
  for (let k = start; k < idx; k++) {
    const s = shorthandOf(tokens[k].text)
    slot += s ? s.count : 1
  }
  return slot
}

/** Entry of a positional layout that covers argument slot `slot`. */
export function entryAt(layout, slot) {
  let i = 1
  for (const p of layout) {
    if (p.variable) return i <= slot ? {entry: p, first: i, offset: slot - i} : null
    if (slot < i + p.span) return {entry: p, first: i, offset: slot - i}
    i += p.span
  }
  return null
}

/** Positional layout of a card for the particle on its first token (phys:n -> n). */
export function layoutOf(card, firstToken) {
  if (card.positional) return card.positional
  if (!card.byParticle) return null
  const m = /:([A-Za-z,]+)/.exec(firstToken)
  const plist = m ? m[1].toLowerCase().split(",") : []
  for (const p of plist) if (card.byParticle[p]) return card.byParticle[p]
  return null
}

// ---------------------------------------------------------------------------
// small formatting helpers

const clip = (s, n = 90) => (s.length > n ? s.slice(0, n - 1) + "…" : s)

function entryLines(e, extra) {
  const out = []
  if (e.unused) out.push("Unused")
  else {
    out.push(e.doc || "")
    if (e.default !== undefined) out.push(`default: ${e.default}`)
  }
  if (extra) out.push(extra)
  return out.filter(Boolean)
}

/** The first line of the card numbered `n` in `block`, for cross-references. */
export function findCard(scan, block, n) {
  for (const c of scan.cards) {
    if (c.block !== block) continue
    const first = /^[ \t]*[*+]?(\d+)/.exec(scan.lines[c.startLine].text)
    if (first && Number(first[1]) === n) return clip(stripInline(scan.lines[c.startLine].text).trim())
  }
  return null
}

function findMaterial(scan, n) {
  for (const c of scan.cards) {
    if (c.block !== "data") continue
    const m = /^[ \t]*m(\d+)(?![A-Za-z0-9])/i.exec(scan.lines[c.startLine].text)
    if (m && Number(m[1]) === n) return clip(stripInline(scan.lines[c.startLine].text).trim())
  }
  return null
}

const macroCache = new Map()
/** Title and per-parameter docs of a macrobody, read from its snippet template. */
export function macroDocs(type) {
  if (macroCache.has(type)) return macroCache.get(type)
  const snip = SNIPPETS.find(s => s.block === "surface" && s.label.toLowerCase() === type)
  let res = null
  if (snip) {
    const params = []
    const lines = snip.template.split("\n")
    const title = (/\$(?!\{)\s*(.*)$/.exec(lines[0]) || [])[1] || snip.title
    for (const ln of lines) {
      const mark = /\$(?!\{)\s?(.*)$/.exec(ln)
      const head = mark ? ln.slice(0, mark.index) : ln
      const doc = mark ? mark[1].trim() : ""
      for (const f of head.matchAll(/\$\{(\d+)(?::([^}]*))?\}/g)) params[Number(f[1]) - 1] = {name: f[2] || "", doc}
    }
    res = {title: title.replace(/^Macrobody:\s*/i, ""), params}
  }
  macroCache.set(type, res)
  return res
}

// ---------------------------------------------------------------------------
// building blocks for the three deck blocks

const particleLines = list =>
  list.split(",").filter(Boolean).map(p => {
    const hit = PARTICLES.find(x => x.label === p.toLowerCase())
    return hit ? `${hit.label}: ${hit.detail}` : null
  }).filter(Boolean)

/** `60c` / `.80c` -> "library 80, class c (continuous-energy neutron)" */
export function libraryNote(s) {
  const m = /^\.?(\d{2,3})([a-z])$/i.exec(s)
  if (!m) return null
  const cls = LIBRARY_CLASSES[m[2].toLowerCase()]
  return `library ${m[1]}, class ${m[2].toLowerCase()}${cls ? ` (${cls})` : ""}`
}

/** `92235.80c` -> {heading, sub, body} or null. */
export function describeZaid(s) {
  const m = /^(\d{1,3})(\d{3})(?:\.(\d{2,3}[a-z]))?$/i.exec(s)
  if (!m) return null
  const Z = Number(m[1]), A = Number(m[2])
  if (Z < 1 || Z >= ELEMENTS.length) return null
  const sym = ELEMENTS[Z]
  const body = [A === 0 ? `${sym}, natural isotopic mix` : A > 300 ? `${sym} with A field ${A} (values above 300 encode a metastable state)` : `${sym}-${A}`]
  if (m[3]) body.push(libraryNote(m[3]))
  else body.push("no library id: the default library for this nuclide is used")
  return {heading: A === 0 ? `${sym} (natural)` : `${sym}-${A}`, sub: `ZAID  Z=${Z}  A=${A}`, body: body.filter(Boolean)}
}

const SAB_NAMES = {
  lwtr: "H in light water", hwtr: "D in heavy water", grph: "graphite",
  poly: "H in polyethylene", be: "beryllium metal",
}

function describeSab(s) {
  const m = /^([A-Za-z][A-Za-z0-9_\-]*)\.(\d{2,3})t$/i.exec(s)
  if (!m) return null
  const name = m[1].toLowerCase()
  return {
    heading: s, sub: "thermal S(α,β) table",
    body: [SAB_NAMES[name] ? `${name}: ${SAB_NAMES[name]}` : `table name: ${name}`, `library id ${m[2]}t`],
  }
}

function keyHover(c, docs, cardLabel) {
  const {active, tok, pos} = c
  const info = docs.keys?.[active.key]
  const out = {from: tok.from, to: tok.to, heading: active.key + (active.particles ? ":" + active.particles : ""), sub: `${cardLabel} keyword`, body: []}
  // cursor in the `:n,p` part
  if (active.particles && pos > active.keyEnd && pos < active.end - 1) {
    const lines = particleLines(active.particles)
    if (lines.length) return {...out, heading: ":" + active.particles, sub: "particle designator", body: lines}
  }
  if (info?.doc) out.body.push(info.doc)
  if (info?.default) out.body.push(`default: ${info.default}`)
  if (info?.enum?.length) out.body.push("values: " + info.enum.join(", "))
  if (docs.extra) out.body.push(docs.extra)
  const value = (/=\s*(\S*)/.exec(tok.text) || [])[1]
  const lib = value && /lib$/.test(active.key) ? libraryNote(value) : null
  if (lib) out.body.push(lib)
  return out.body.length || docs.keepEmpty ? out : null
}

function shorthandHover(c, slot) {
  const s = shorthandOf(c.tok.text)
  if (!s) return null
  const last = slot + s.count - 1
  return {
    from: c.tok.from, to: c.tok.to, heading: c.tok.text, sub: "entry shorthand",
    body: [SHORTHAND[s.kind], s.count > 1 ? `fills arguments ${slot}–${last}` : `fills argument ${slot}`],
  }
}

function numberUnder(tok, pos, re) {
  for (const m of tok.text.matchAll(re)) {
    const a = tok.from + m.index, b = a + m[0].length
    if (pos >= a && pos < b) return {text: m[0], from: a, to: b}
  }
  return null
}

// ---- data block -------------------------------------------------------------

function describeData(c) {
  const {tokens, idx, tok, pos, active, scan} = c
  const first = tokens[0].text
  const id = cardIdOf(first)
  const card = id && CARDS[id]
  if (!card) return null

  if (idx === 0) {
    const colon = first.indexOf(":")
    if (colon >= 0 && pos > tok.from + colon) {
      const lines = particleLines(first.slice(colon + 1))
      if (lines.length) return {from: tok.from, to: tok.to, heading: first.slice(colon), sub: "particle designator", body: lines}
    }
    const info = cardInfo(id).split("\n")
    const label = CATEGORY_LABEL[card.category] ?? card.category
    return {from: tok.from, to: tok.to, heading: first, sub: info[0] === label ? label : `${info[0]}  ·  ${label}`, body: info.slice(1)}
  }

  if (active && pos >= active.from) return keyHover(c, card, id)

  if (id === "mt") {
    const sab = describeSab(tok.text)
    if (sab) return {from: tok.from, to: tok.to, ...sab}
  }
  if (id === "m" || id === "mx") {
    const slot = slotOf(tokens, idx, 1)
    const sh = shorthandHover(c, slot)
    if (sh) return sh
    if (slot % 2 === 1) {
      const z = describeZaid(tok.text)
      if (z) return {from: tok.from, to: tok.to, ...z}
    } else if (/^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i.test(tok.text)) {
      const v = Number(tok.text)
      return {from: tok.from, to: tok.to, heading: tok.text, sub: "fraction", body: [v < 0 ? "negative: weight (mass) fraction" : "positive: atom fraction"]}
    }
    return null
  }

  const layout = layoutOf(card, first)
  if (layout) {
    const slot = slotOf(tokens, idx, 1)
    const sh = shorthandHover(c, slot)
    if (sh) return sh
    const hit = entryAt(layout, slot)
    if (hit) {
      const e = hit.entry
      const extra = e.span > 1 ? `value ${hit.offset + 1} of ${e.span}` : e.variable && hit.offset > 0 ? `value ${hit.offset + 1} of the list` : null
      return {from: tok.from, to: tok.to, heading: `${id} argument ${slot}`, sub: card.title ?? id, body: entryLines(e, extra)}
    }
  }
  if (card.flags?.includes(tok.text.toLowerCase())) {
    return {from: tok.from, to: tok.to, heading: tok.text, sub: `${id} flag`, body: [`Flag accepted by the ${id} card.`]}
  }
  // shorthand on cards without a documented layout (e4 0.1 3i 20)
  const prev = tokens[idx - 1]?.text
  if (/\d/.test(tok.text) || (prev && (/^[+-]?[\d.]/.test(prev) || shorthandOf(prev)))) {
    const sh = shorthandHover(c, slotOf(tokens, idx, 1))
    if (sh) return sh
  }
  return null
}

// ---- cell block -------------------------------------------------------------


function describeCell(c) {
  const {tokens, idx, tok, pos, active, scan} = c
  const mk = (heading, sub, body, range = tok) => ({from: range.from, to: range.to, heading, sub, body: body.filter(Boolean)})

  if (active && pos >= active.from) {
    const doc = CELL_KEY_DOCS[active.key]
    const keyed = {keys: {[active.key]: {doc}}}
    return keyHover(c, keyed, "cell")
  }
  const second = tokens[1]?.text.toLowerCase()

  if (idx === 0) return mk(`Cell ${tok.text}`, "cell number", [])
  if (second === "like") {
    if (idx === 1) return mk("like … but", "cell copy", ["Create this cell as a copy of another cell, then apply the keywords that follow `but`."])
    if (idx === 2) {
      const def = /^\d+$/.test(tok.text) ? findCard(scan, "cell", Number(tok.text)) : null
      return mk(`Cell ${tok.text}`, "cell being copied", [def ?? `Cell ${tok.text} is not defined in this deck`])
    }
    if (tok.text.toLowerCase() === "but") return mk("but", "cell copy", ["Separates the source cell from the keywords that override it."])
    return null
  }
  if (idx === 1) {
    if (tok.text === "0") return mk("Void cell", "material", ["Material 0 marks a void: no density follows and no collisions occur."])
    const n = Number(tok.text)
    const def = Number.isInteger(n) ? findMaterial(scan, n) : null
    return mk(`Material ${tok.text}`, "material number", [def ?? `No m${tok.text} card in the data block`])
  }
  const isVoid = second === "0"
  if (idx === 2 && !isVoid) {
    const v = Number(tok.text)
    if (Number.isNaN(v)) return null
    return mk(tok.text, "cell density", [v < 0 ? "negative: mass density in g/cm³" : "positive: atom density in 10²⁴ atoms/cm³ (atoms per barn-cm)"])
  }
  // geometry: surface numbers, '#' complements, ':' unions
  const colonAt = tok.text.indexOf(":")
  if (colonAt >= 0 && pos === tok.from + colonAt) return mk(":", "union", ["Boolean union (OR) of the regions on either side."])
  if (tok.text[pos - tok.from] === "#" && tok.text[pos - tok.from + 1] === "(") {
    return mk("#( … )", "boolean operator", ["Complement of the parenthesised region: everything outside it."], {from: pos, to: pos + 1})
  }
  const num = numberUnder(tok, pos, /#?[+\-]?\d+/g)
  if (!num) return null
  if (num.text.startsWith("#")) {
    const n = Number(num.text.slice(1))
    const def = findCard(scan, "cell", n)
    return mk(`Complement of cell ${n}`, "boolean operator", ["Everything outside cell " + n + ".", def ?? `Cell ${n} is not defined in this deck`], num)
  }
  const n = Math.abs(Number(num.text))
  const neg = num.text.startsWith("-")
  const def = findCard(scan, "surface", n)
  return mk(`Surface ${n}`, neg ? "negative sense (inside / below)" : "positive sense (outside / above)",
    [def ?? `Surface ${n} is not defined in the surface block`], num)
}

// ---- surface block ----------------------------------------------------------

function describeSurface(c) {
  const {tokens, idx, tok} = c
  const mk = (heading, sub, body) => ({from: tok.from, to: tok.to, heading, sub, body: body.filter(Boolean)})
  const numeric = t => /^[-+*]?\d+$/.test(t)

  if (idx === 0) {
    const prefix = tok.text[0]
    const note = prefix === "*" ? "reflecting surface" : prefix === "+" ? "white-boundary surface" : "surface number"
    return mk(`Surface ${tok.text.replace(/^[*+]/, "")}`, note, [])
  }
  const typeIdx = numeric(tokens[1].text) ? 2 : 1
  if (typeIdx === 2 && idx === 1) {
    const v = Number(tokens[1].text)
    return mk(tok.text, v < 0 ? "periodic surface" : "coordinate transformation", [v < 0 ? `Periodic with surface ${-v}.` : `Surface is transformed by TR${v}.`])
  }
  const type = tokens[typeIdx]?.text.toLowerCase()
  if (!type) return null
  if (idx === typeIdx) {
    const kind = SURFACE_TYPES[type]
    if (!kind) return null
    if (kind === "macrobody") {
      const m = macroDocs(type)
      return mk(type, "macrobody", [m ? m.title : "", ...(m ? m.params.filter(Boolean).map((p, i) => `${i + 1}: ${p.name} - ${p.doc}`) : [])])
    }
    const names = SURFACE_PARAMS[type] ?? []
    return mk(type, "surface type", [SURFACE_DOCS[type], names.length ? "parameters: " + names.join(", ") : ""])
  }
  if (idx < typeIdx) return null
  const slot = slotOf(tokens, idx, typeIdx + 1)
  const sh = shorthandHover(c, slot)
  if (sh) return sh
  if (SURFACE_TYPES[type] === "macrobody") {
    const p = macroDocs(type)?.params[slot - 1]
    return p ? mk(`${type} ${p.name}`, `parameter ${slot}`, [p.doc]) : null
  }
  const name = SURFACE_PARAMS[type]?.[slot - 1]
  return name ? mk(`${type}: ${name}`, `parameter ${slot}`, []) : null
}

// ---------------------------------------------------------------------------

/**
 * @returns {{from:number, to:number, heading:string, sub?:string, body:string[]}|null}
 */
const PLACEHOLDER = /(?<!\{)\{([A-Za-z0-9_][\w-]*)(?::([^{}\n]+))?\}(?!\})/g

/** The placeholder under the pointer ({name} / {name:format}), if any. */
function describePlaceholder(line, pos) {
  PLACEHOLDER.lastIndex = 0
  for (let m; (m = PLACEHOLDER.exec(line.text));) {
    const from = line.from + m.index, to = from + m[0].length
    if (pos >= from && pos < to) {
      return {from, to, heading: `{${m[1]}}`, sub: "parameter-study placeholder",
              body: ["Each case of the study puts its value of " + m[1] + " here (Parameterization).",
                     m[2] ? `Written with the format ${m[2]} (Python's format mini-language).`
                          : "Written as the value is (give a format as {" + m[1] + ":.4g})."]}
    }
  }
  return null
}

export function describeAt(text, pos, scan = scanDeck(text)) {
  const li = lineIndexAt(scan.lines, pos)
  const line = scan.lines[li]
  if (line && line.text.indexOf("{") >= 0) {
    const ph = describePlaceholder(line, pos)
    if (ph) return ph
  }
  const block = scan.blockOfLine[li]
  if (block !== "cell" && block !== "surface" && block !== "data") return null
  if (isCommentCard(line.text)) return null
  if (pos - line.from >= stripInline(line.text).length) return null
  const card = scan.cardOfLine[li]
  if (!card) return null
  const tokens = cardTokens(scan, card)
  const idx = tokens.findIndex(t => pos >= t.from && pos < t.to)
  if (idx < 0) return null
  const occs = keyOccurrences(scan, card)
  let active = null
  for (const o of occs) if (o.from <= pos) active = o
  const c = {scan, card, tokens, idx, tok: tokens[idx], pos, active, block}
  if (block === "data") return describeData(c)
  if (block === "cell") return describeCell(c)
  return describeSurface(c)
}
