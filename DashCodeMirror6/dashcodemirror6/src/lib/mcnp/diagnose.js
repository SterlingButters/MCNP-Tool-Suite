// Deck diagnostics: pure functions, no CodeMirror imports.
//
//   diagnose(text, scan?, options?) -> [{from, to, severity, message}]
//
// Checks: over-long lines, duplicate cell/surface/material numbers, surfaces,
// cells and materials that cells refer to but the deck never defines, unknown
// data-card mnemonics, text after the last block. Reference checks are skipped
// when the deck has a `read` card, because the missing cards may live in the
// file that is read.

import {CARDS} from "./catalog.generated.js"
import {scanDeck, isCommentCard, stripInline, columnsOf, indexPastColumn} from "./scan.js"
import {cardIdOf} from "./context.js"
import {cardTokens, keyOccurrences} from "./describe.js"

export const DEFAULTS = {
  maxColumns: 128,      // MCNP6 reads 128 columns, MCNP5 only 80; null disables
  references: true,     // undefined surface / cell / material references
  duplicates: true,
  unknownCards: true,   // data cards whose mnemonic is not in the catalog
  trailingText: true,
}

export function diagnose(text, scan = scanDeck(text), options = {}) {
  const o = {...DEFAULTS, ...options}
  const out = []
  const add = (from, to, severity, message) => out.push({from, to: Math.max(to, from + 1), severity, message})
  const {lines} = scan

  // ---- over-long lines -------------------------------------------------------
  if (o.maxColumns) {
    for (let i = 0; i < lines.length; i++) {
      const l = lines[i]
      if (scan.blockOfLine[i] === "post") continue
      const width = columnsOf(l.text) // tabs count up to 8 columns, as in MCNP
      if (width > o.maxColumns) {
        add(l.from + indexPastColumn(l.text, o.maxColumns), l.to, "error",
          `Line is ${width} columns; MCNP reads at most ${o.maxColumns} (MCNP5: 80), so the rest of the line is ignored.`)
      }
    }
  }

  // ---- collect definitions ------------------------------------------------------
  const cells = new Map(), surfaces = new Map(), materials = new Map()
  let hasRead = false
  const dup = (map, n, tok, what, line) => {
    if (map.has(n)) {
      if (o.duplicates) add(tok.from, tok.to, "error", `${what} ${n} is already defined on line ${map.get(n) + 1}.`)
    } else map.set(n, line)
  }
  const parsed = []
  for (const card of scan.cards) {
    const tokens = cardTokens(scan, card)
    if (!tokens.length) continue
    parsed.push({card, tokens})
    const first = tokens[0]
    if (card.block === "cell" && /^\d+$/.test(first.text)) dup(cells, Number(first.text), first, "Cell", card.startLine)
    else if (card.block === "surface") {
      const m = /^[*+]?(\d+)$/.exec(first.text)
      if (m) dup(surfaces, Number(m[1]), first, "Surface", card.startLine)
    } else if (card.block === "data") {
      const id = cardIdOf(first.text)
      if (id === "read") hasRead = true
      const mm = /^m(\d+)$/i.exec(first.text)
      if (mm) dup(materials, Number(mm[1]), first, "Material", card.startLine)
    }
  }

  // ---- cell references -------------------------------------------------------------
  if (o.references && !hasRead) {
    for (const {card, tokens} of parsed) {
      if (card.block !== "cell" || tokens.length < 2) continue
      const second = tokens[1].text
      if (second.toLowerCase() === "like") {
        const t = tokens[2]
        if (t && /^\d+$/.test(t.text) && !cells.has(Number(t.text))) add(t.from, t.to, "warning", `Cell ${t.text} is not defined.`)
        continue
      }
      if (/^\d+$/.test(second) && second !== "0" && !materials.has(Number(second))) {
        add(tokens[1].from, tokens[1].to, "warning", `Material ${second} has no m${second} card in the data block.`)
      }
      const start = second === "0" ? 2 : 3
      const keys = keyOccurrences(scan, card)
      const stop = keys.length ? keys[0].from : Infinity
      for (const t of tokens.slice(start)) {
        if (t.from >= stop) break
        if (!/^[\d#+\-:().]+$/.test(t.text)) continue
        for (const m of t.text.matchAll(/(#?)[+\-]?(\d+)(?:\.\d+)?/g)) {
          const n = Number(m[2]), from = t.from + m.index, to = from + m[0].length
          if (m[1] === "#") {
            if (!cells.has(n)) add(from, to, "warning", `Cell ${n} is not defined.`)
          } else if (!surfaces.has(n)) add(from, to, "warning", `Surface ${n} is not defined in the surface block.`)
        }
      }
    }
  }

  // ---- unknown data cards -----------------------------------------------------------
  if (o.unknownCards) {
    for (const {card, tokens} of parsed) {
      if (card.block !== "data") continue
      const id = cardIdOf(tokens[0].text)
      if (id && !CARDS[id]) add(tokens[0].from, tokens[0].to, "info", `Unknown data card "${tokens[0].text}".`)
    }
  }

  // ---- text after the last block --------------------------------------------------------
  if (o.trailingText) {
    for (let i = 0; i < lines.length; i++) {
      if (scan.blockOfLine[i] === "post" && lines[i].text.trim() && !isCommentCard(lines[i].text)) {
        add(lines[i].from, lines[i].to, "info", "Text after the data block is ignored by MCNP.")
        break
      }
    }
  }
  return out.sort((a, b) => a.from - b.from)
}
