// The sections of a deck, read and written as plain strings.
//
// A section is the part of the deck under one banner comment, e.g.
//
//   c ------ Tally Specification --------------------------------------
//   f4:n 1
//   e4 0.1 1 14
//
// is the section "tallies" = "f4:n 1\ne4 0.1 1 14". Banners are comment cards
// ("c", a blank, three or more dashes, the section's name), so MCNP ignores
// them. The cell and surface blocks hold one section each (the whole block,
// minus the banner); the data block is cut into sections by its banners. The
// title is the first line after the optional message block.
//
// This is the one place that says which sections exist. The Dash component
// has one prop per entry (see SECTION_PROPS and the component's propTypes),
// and the starter deck (template.js) is made from the same table. To add a
// section: add a row here and a matching prop to the component.
//
// Everything here works on strings, so it can be tested without an editor.

import {scanDeck, isBlank} from "./scan.js"

export const SECTIONS = [
  {prop: "cells", block: "cell", banner: "Cell Specification"},
  {prop: "surfaces", block: "surface", banner: "Surface Specification"},
  {prop: "physics", block: "data", banner: "Physics Specification"},
  {prop: "materials", block: "data", banner: "Material Specification"},
  {prop: "sdef", block: "data", banner: "SDEF Specification"},
  {prop: "tallies", block: "data", banner: "Tally Specification"},
  {prop: "variance", block: "data", banner: "Variance Reduction Specification"},
  {prop: "termination", block: "data", banner: "Termination Specification"},
]

/** Names of the props, title first. */
export const SECTION_PROPS = ["title", ...SECTIONS.map(s => s.prop)]

const BY_PROP = Object.fromEntries(SECTIONS.map(s => [s.prop, s]))
const BLOCK_ORDER = ["cell", "surface", "data"]

export const BANNER_WIDTH = 80 // MCNP5 reads 80 columns, MCNP6 128

/** `c ------ Title ----------...` padded with dashes to `width` columns. */
export function banner(text, width = BANNER_WIDTH) {
  const head = `c ------ ${text} `
  return head + "-".repeat(Math.max(3, width - head.length))
}

// ---- finding the sections ------------------------------------------------------

const BANNER = /^ {0,4}[cC][ \t]+-{3,}[ \t]*(.*?)[ \t]*-*[ \t]*$/
const normName = s => s.trim().replace(/\s+/g, " ").toLowerCase()
const PROP_OF_BANNER = new Map(SECTIONS.map(s => [normName(s.banner), s.prop]))

/** The section a banner line opens, or null if the line is not a banner of one. */
export function bannerProp(line) {
  const m = BANNER.exec(line)
  return m ? PROP_OF_BANNER.get(normName(m[1])) || null : null
}

const lineEnd = l => l.from + l.text.length // without the "\r" of a CRLF line

/**
 * Where everything is, as line numbers. `sections[prop]` = {banner, first, last}:
 * the banner line (null when the block has none) and the first and last line
 * of the content (first > last when there is none). A section is missing from
 * the object when the deck has no such block, or (data block) no such banner.
 */
function layout(text) {
  const scan = scanDeck(text)
  const {lines, blockOfLine} = scan
  const isContinue = /^\s*continue(?![A-Za-z0-9_])/i.test(lines[scan.titleLine]?.text ?? "")

  const range = {cell: null, surface: null, data: null}
  for (let i = scan.titleLine + 1; i < lines.length; i++) {
    const b = blockOfLine[i]
    if (!(b in range) || isBlank(lines[i].text)) continue
    if (range[b]) range[b].last = i
    else range[b] = {first: i, last: i}
  }

  const sections = {}
  for (const block of ["cell", "surface"]) {
    const r = range[block]
    if (!r) continue
    const {prop} = SECTIONS.find(s => s.block === block)
    let at = null
    for (let i = r.first; i <= r.last && at === null; i++) if (bannerProp(lines[i].text) === prop) at = i
    sections[prop] = at === null ? {banner: null, first: r.first, last: r.last} : {banner: at, first: at + 1, last: r.last}
  }
  if (range.data) {
    const found = []
    const seen = new Set()
    for (let i = range.data.first; i <= range.data.last; i++) {
      const prop = bannerProp(lines[i].text)
      if (prop && BY_PROP[prop].block === "data" && !seen.has(prop)) { seen.add(prop); found.push([i, prop]) }
    }
    found.forEach(([at, prop], n) => {
      sections[prop] = {banner: at, first: at + 1, last: n + 1 < found.length ? found[n + 1][0] - 1 : range.data.last}
    })
  }
  return {scan, lines, range, sections, isContinue}
}

// ---- reading -------------------------------------------------------------------

/**
 * Every section as a string: {title, cells, surfaces, ...}. A section the deck
 * does not have is "". Lines are joined with "\n", the banner is not included.
 */
export function sectionsOf(text) {
  const {scan, lines, sections} = layout(text)
  const out = {title: lines[scan.titleLine]?.text ?? ""}
  for (const {prop} of SECTIONS) {
    const s = sections[prop]
    out[prop] = s && s.first <= s.last ? lines.slice(s.first, s.last + 1).map(l => l.text).join("\n") : ""
  }
  return out
}

// ---- writing -------------------------------------------------------------------

/** The lines of a section value. Blank lines go: in a deck a blank line ends the block. */
const contentLines = content => String(content ?? "").split(/\r?\n/).filter(l => !isBlank(l))

const splice = (text, from, to, insert) => text.slice(0, from) + insert + text.slice(to)

/** Add the block `block` (starting with `first`, a list of lines) after the last content of the deck. */
function appendBlock(text, block, first) {
  const {scan, lines} = layout(text)
  const eol = text.includes("\r\n") ? "\r\n" : "\n"
  let last = scan.titleLine // the last line with content
  for (let i = lines.length - 1; i > scan.titleLine; i--) if (!isBlank(lines[i].text)) { last = i; break }
  const at = lineEnd(lines[last])
  // the cell block follows the title directly; the others after a blank line
  const gap = block === "cell" ? eol : eol + eol
  return splice(text, at, at, gap + first.join(eol))
}

function setTitle(text, value) {
  const {scan, lines} = layout(text)
  const l = lines[scan.titleLine]
  const title = String(value ?? "").split(/\r?\n/)[0]
  return splice(text, l.from, lineEnd(l), title)
}

/**
 * Replace one section. `content` is the section's cards as text. Everything
 * else in the deck stays exactly as it is. A section the deck does not have
 * yet is added with its banner (and the blocks before it, if those are
 * missing too); setting a missing section to "" does nothing.
 */
export function setSection(text, prop, content) {
  if (prop === "title") return setTitle(text, content)
  const sec = BY_PROP[prop]
  if (!sec) return text
  const lines = contentLines(content)
  let L = layout(text)
  if (L.isContinue && sec.block !== "data") return text // a restart deck has data cards only
  const eol = text.includes("\r\n") ? "\r\n" : "\n"

  const at = L.sections[prop]
  if (at) {
    const has = at.first <= at.last
    if (has && lines.length) return splice(text, L.lines[at.first].from, lineEnd(L.lines[at.last]), lines.join(eol))
    if (has) { // clearing
      if (at.banner === null) return splice(text, L.lines[at.first].from, lineEnd(L.lines[at.last]), banner(sec.banner)) // a block cannot be empty
      return splice(text, lineEnd(L.lines[at.banner]), lineEnd(L.lines[at.last]), "") // keep the banner
    }
    if (!lines.length) return text
    const pos = lineEnd(L.lines[at.banner])
    return splice(text, pos, pos, eol + lines.join(eol))
  }

  if (!lines.length) return text
  // The section is new: make sure the blocks before it exist, then add it.
  let t = text
  for (const block of BLOCK_ORDER) {
    if (block === sec.block) break
    if (!layout(t).range[block]) t = appendBlock(t, block, [banner(SECTIONS.find(s => s.block === block).banner)])
  }
  L = layout(t)
  if (!L.range[sec.block]) return appendBlock(t, sec.block, [banner(sec.banner), ...lines])
  // the data block exists but has no banner for this section: add it at the end of the block
  const pos = lineEnd(L.lines[L.range[sec.block].last])
  return splice(t, pos, pos, eol + [banner(sec.banner), ...lines].join(eol))
}

/** Apply several sections at once: `values` maps prop names to strings; unknown names are ignored. */
export function applySections(text, values) {
  let t = text
  for (const prop of SECTION_PROPS) if (values[prop] !== undefined && values[prop] !== null) t = setSection(t, prop, values[prop])
  return t
}
