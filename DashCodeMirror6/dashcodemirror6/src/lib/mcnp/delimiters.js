// Block delimiters: a comment-style line the editor draws above the cell, surface and
// data blocks,
//
//   c ------ Cell cards ---------------------------------------------------------
//
// It is drawn by the editor, not part of the text: it can't be edited, selected or
// deleted, and the deck (the `value`, the file) never contains it. It sits after the
// line that ends the previous block (the title, or the blank separator line), which is
// also where the block's fold starts (fold.js), so a folded block keeps its delimiter in
// view, with the "⋯ n lines" marker under it.
//
// Where the blocks are comes from the text (blank-line separated, as scan.js reads a
// deck), not from the syntax tree: a block holding only comment cards (a fresh template)
// has no node in the tree but still gets its delimiter. The field recomputes only when
// an edit can move a block boundary; typing inside a card just maps the positions.
import {StateField} from "@codemirror/state"
import {Decoration, EditorView, WidgetType} from "@codemirror/view"
import {banner} from "./sections.js"

const NAMES = ["cell", "surface", "data"]
export const DELIMITER_LABELS = {cell: "Cell cards", surface: "Surface cards", data: "Data cards"}

const blank = s => /^[ \t\r]*$/.test(s)

/**
 * The blocks of a deck, in order: {name, anchorTo, from, to}, as positions: `anchorTo`
 * the end of the line before the block (the title, or the blank line ending the
 * previous block; -1 when there is none), `from`..`to` the block's lines (from the start
 * of its first line to the end of its last non-blank line). Works on a CodeMirror Text.
 */
export function deckBlocks(doc) {
  const out = []
  const n = doc.lines
  let i = 1
  if (/^message:/i.test(doc.line(1).text)) {               // the message block
    while (i <= n && !blank(doc.line(i).text)) i++
    while (i <= n && blank(doc.line(i).text)) i++
  }
  if (i > n) return out
  const title = doc.line(i++)
  let b = /^\s*continue(?![A-Za-z0-9_])/i.test(title.text) ? 2 : 0
  let cur = null, prev = title, pending = false
  for (; i <= n; i++) {
    const line = doc.line(i)
    if (blank(line.text)) {
      if (cur) pending = true
      prev = line
      continue
    }
    if (pending) {                     // content after a blank line: the next block
      b++
      pending = false
      cur = null
      if (b >= NAMES.length) break     // past the data block: text MCNP doesn't read
    }
    if (!cur) {
      cur = {name: NAMES[b], anchorTo: prev ? prev.to : -1, from: line.from, to: line.to}
      out.push(cur)
    }
    cur.to = line.to
    prev = line
  }
  return out
}

/** Can this transaction move a block boundary? Not when every change stays inside one
 * line that is non-blank before and after, below the title. */
function structural(tr, blocks) {
  if (!blocks.length) return true
  const head = blocks[0].anchorTo                       // end of the title line
  let moved = false
  tr.changes.iterChanges((fromA, toA, fromB, toB, inserted) => {
    if (moved) return
    if (fromA <= head + 1 || inserted.lines > 1) { moved = true; return }
    const a = tr.startState.doc.lineAt(fromA)
    if (toA > a.to || blank(a.text)) { moved = true; return }
    const bl = tr.state.doc.lineAt(fromB)
    if (toB > bl.to || blank(bl.text)) moved = true
  })
  return moved
}

class Delimiter extends WidgetType {
  constructor(name) { super(); this.name = name }
  eq(other) { return other.name === this.name }
  toDOM() {
    const el = document.createElement("div")
    el.className = "cm-mcnp-delimiter"
    el.textContent = banner(DELIMITER_LABELS[this.name])
    el.title = `${DELIMITER_LABELS[this.name]}: drawn by the editor, not part of the deck`
    el.setAttribute("role", "separator")
    el.setAttribute("aria-label", DELIMITER_LABELS[this.name])
    return el
  }
}

const WIDGETS = Object.fromEntries(NAMES.map(n => [n, new Delimiter(n)]))

function decorations(blocks) {
  return Decoration.set(blocks.map(bl => bl.anchorTo >= 0
    // after the line before the block: still drawn when that line's fold hides the block
    ? Decoration.widget({widget: WIDGETS[bl.name], block: true, side: 1}).range(bl.anchorTo)
    : Decoration.widget({widget: WIDGETS[bl.name], block: true, side: -1}).range(bl.from)))
}

/** {blocks, deco} of the current document. */
export const blockField = StateField.define({
  create(state) {
    const blocks = deckBlocks(state.doc)
    return {blocks, deco: decorations(blocks)}
  },
  update(value, tr) {
    if (!tr.docChanged) return value
    if (structural(tr, value.blocks)) {
      const blocks = deckBlocks(tr.state.doc)
      return {blocks, deco: decorations(blocks)}
    }
    const map = (pos, assoc) => (pos < 0 ? pos : tr.changes.mapPos(pos, assoc))
    const blocks = value.blocks.map(bl => ({
      name: bl.name, anchorTo: map(bl.anchorTo, 1), from: map(bl.from, -1), to: map(bl.to, 1),
    }))
    return {blocks, deco: value.deco.map(tr.changes)}
  },
  provide: f => EditorView.decorations.from(f, v => v.deco),
})

const cache = new WeakMap()

/** The deck's blocks: from the field when the editor has it, else computed (cached). */
export function blocksOf(state) {
  const v = state.field(blockField, false)
  if (v) return v.blocks
  let blocks = cache.get(state.doc)
  if (!blocks) cache.set(state.doc, blocks = deckBlocks(state.doc))
  return blocks
}

const delimiterTheme = EditorView.baseTheme({
  ".cm-mcnp-delimiter": {
    padding: "0 2px 0 6px", whiteSpace: "pre", overflow: "hidden", fontStyle: "italic",
    userSelect: "none", cursor: "default", opacity: "0.85",
  },
})

/** The delimiters (and the block positions folding uses). */
export const mcnpDelimiters = [blockField, delimiterTheme]
