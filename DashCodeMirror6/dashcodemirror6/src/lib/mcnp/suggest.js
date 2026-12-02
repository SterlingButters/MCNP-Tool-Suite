// Turn a position context into completion options. No CodeMirror imports:
// options are plain objects, and completion.js adapts them to CodeMirror.
//
// option: {label, type, detail?, info?, apply?, template?, boost?}
//   apply     text to insert instead of the label
//   template  CodeMirror snippet template (${1:x} fields) to insert instead

import {CARDS, CELL_KEYS} from "./catalog.generated.js"
import {SURFACE_TYPES} from "./vocab.js"
import {SNIPPETS} from "./snippets.generated.js"
import {PARTICLES, CELL_KEY_DOCS, SURFACE_DOCS, CATEGORY_LABEL} from "./catalog.extra.js"
import {contextAt} from "./context.js"

/** Cell keywords that take a particle designator (imp:n=1). */
export const PARTICLE_CELL_KEYS = new Set(["imp", "ext", "fcl", "wwn", "dxc", "elpt", "unc"])

const unique = (arr, key) => {
  const seen = new Set()
  return arr.filter(x => (seen.has(x[key]) ? false : seen.add(x[key])))
}

/** Short description of a card's argument layout, for the completion info panel. */
export function cardInfo(id) {
  const c = CARDS[id]
  if (!c) return ""
  const lines = []
  if (c.title) lines.push(c.title)
  else lines.push(CATEGORY_LABEL[c.category] ?? c.category)
  const pos = c.positional ?? (c.byParticle && Object.values(c.byParticle)[0]) ?? []
  let i = 1
  for (const p of pos.slice(0, 8)) {
    if (p.unused) { i += p.span; continue }
    lines.push(`${i}: ${p.doc ?? ""}${p.default ? `  (${p.default})` : ""}`)
    i += p.span
  }
  if (pos.length > 8) lines.push("…")
  const keys = Object.keys(c.keys)
  if (keys.length) lines.push("keywords: " + keys.slice(0, 12).join(" ") + (keys.length > 12 ? " …" : ""))
  return lines.join("\n")
}

let cardNameOptions = null
function dataCardOptions() {
  if (cardNameOptions) return cardNameOptions
  const snips = SNIPPETS.filter(s => s.block === "data")
  const snipLabels = new Set(snips.map(s => s.label.toLowerCase()))
  const out = snips.map(s => ({
    label: s.label, type: "snippet", detail: s.title, info: cardInfo(s.cardId), template: s.template, boost: 5,
  }))
  for (const [id, c] of Object.entries(CARDS)) {
    if (snipLabels.has(id)) continue
    out.push({label: id, type: "card", detail: c.title ?? CATEGORY_LABEL[c.category], info: cardInfo(id), boost: 0})
  }
  return (cardNameOptions = out)
}

let surfaceOptions = null
function surfaceTypeOptions() {
  if (surfaceOptions) return surfaceOptions
  const macros = SNIPPETS.filter(s => s.block === "surface")
  const macroLabels = new Set(macros.map(s => s.label.toLowerCase()))
  const out = macros.map(s => ({
    label: s.label.toLowerCase(), type: "macrobody", detail: s.title.replace(/ macrobody$/i, "") + " (macrobody)",
    info: s.template.split("\n").map(l => l.replace(/\$\{\d+(?::([^}]*))?\}/g, "$1")).join("\n"),
    template: s.template.replace(/^[A-Za-z]+/, m => m.toLowerCase()), boost: 5,
  }))
  for (const [id, kind] of Object.entries(SURFACE_TYPES)) {
    if (macroLabels.has(id)) continue
    out.push({label: id, type: "surface", detail: SURFACE_DOCS[id] ?? kind, boost: 0})
  }
  return (surfaceOptions = out)
}

/** Keywords of a data card that are not yet used in `text`. */
function keyOptions(ctx) {
  const c = CARDS[ctx.cardId]
  if (!c) return []
  const used = new Set((ctx.text.match(/[A-Za-z_][A-Za-z0-9_]*(?=(?::[A-Za-z,]*)?\s*=)/g) || []).map(s => s.toLowerCase()))
  const out = []
  for (const [k, v] of Object.entries(c.keys)) {
    if (used.has(k)) continue
    out.push({label: k, type: "property", apply: k + "=", detail: v.default ? `= ${v.default}` : undefined, info: v.doc, boost: 2})
  }
  for (const f of c.flags) out.push({label: f, type: "flag", detail: "flag", boost: 0})
  return out
}

function valueOptions(ctx) {
  const key = ctx.key
  const en = (ctx.cardId && CARDS[ctx.cardId]?.keys[key]?.enum) || []
  return en.map(v => ({label: v, type: "enum", detail: key}))
}

function particleOptions(ctx) {
  const seg = ctx.partial.slice(ctx.partial.lastIndexOf(",") + 1)
  const taken = new Set(ctx.partial.split(",").filter(Boolean))
  return {
    from: ctx.from + (ctx.partial.length - seg.length),
    // boost keeps the common ones (n, p, e) at the top of the unfiltered list
    options: PARTICLES.filter(p => !taken.has(p.label)).map(p => ({
      label: p.label, type: "particle", detail: p.detail, boost: PARTICLES.length - PARTICLES.indexOf(p),
    })),
  }
}

/**
 * @returns {{from:number, options:object[]}|null}
 */
export function suggest(text, pos, {explicit = false} = {}, scan) {
  const ctx = contextAt(text, pos, scan)
  if (ctx.inComment || ctx.kind === "none") return null
  const typed = ctx.partial.length > 0

  switch (ctx.kind) {
    case "particle": {
      const r = particleOptions(ctx)
      return r.options.length ? r : null
    }
    case "value": {
      const options = valueOptions(ctx)
      return options.length ? {from: ctx.from, options} : null // enumerations pop up right after `=`
    }
    case "cardName": {
      if (!typed && !explicit) return null
      if (/\d/.test(ctx.partial)) return null // the name is finished once digits start
      return {from: ctx.from, options: dataCardOptions()}
    }
    case "key": {
      if (!typed && !explicit) return null
      const options = keyOptions(ctx)
      return options.length ? {from: ctx.from, options} : null
    }
    case "surfaceType": {
      if (!typed && !explicit) return null
      return {from: ctx.from, options: surfaceTypeOptions()}
    }
    case "cellFirst": {
      if (!typed && !explicit) return null
      return {from: ctx.from, options: [{label: "like", type: "keyword", detail: "copy of another cell", template: "like ${1:n} but ${2}", boost: 3}]}
    }
    case "cellKey": {
      if (!typed && !explicit) return null
      const used = new Set((ctx.text.match(/[A-Za-z]+(?=(?::[A-Za-z,]*)?\s*=)/g) || []).map(s => s.toLowerCase()))
      const options = CELL_KEYS.filter(k => !used.has(k)).map(k => ({
        label: k, type: "property", apply: k + (PARTICLE_CELL_KEYS.has(k) ? ":n=" : "="), info: CELL_KEY_DOCS[k], detail: CELL_KEY_DOCS[k]?.split(/[.:(]/)[0],
      }))
      return options.length ? {from: ctx.from, options: unique(options, "label")} : null
    }
    default:
      return null
  }
}
