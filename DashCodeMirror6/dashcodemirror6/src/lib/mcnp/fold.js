// Code folding for MCNP decks.
//
// What folds, and from which line (the fold always starts at the end of that line, so
// the line itself stays visible and the rest collapses into a "⋯ n lines" marker):
//
//   * a card that runs over several lines (continuation lines, '&'), any block;
//   * a source distribution: the SIn line folds SIn / SPn / SBn / DSn together, when
//     they follow one another;
//   * a response: the DEn line folds DEn + DFn;
//   * a tally: the Fn line folds the tally with the cards of the same number that
//     follow it (En, Tn, Cn, FMn, DEn/DFn, EMn, FCn, …), so a tally with its binning and
//     response collapses to one line, and each part still folds on its own;
//   * a block (cells, surfaces, data): from the blank line (or the title) before it, so
//     the block's delimiter (drawn after that line, delimiters.js) stays in view;
//   * a run of three or more comment cards.
//
// A line offers one fold: the largest structure that starts on it. Cards are found in
// the Lezer tree (one index per tree, cached), card names from the card's first word.
import {foldService, foldNodeProp, syntaxTree} from "@codemirror/language"
import {blocksOf} from "./delimiters.js"

const COMMENT = /^ {0,4}c( |$)/i
const HEAD = /^ {0,4}([*+]?)([a-z]+)(\d*)/i
const DIST = new Set(["si", "sp", "sb", "ds"])
const RESPONSE = new Set(["de", "df"])
// cards that belong to tally n (manual 5.9) and follow its F card
const TALLY_PARTS = new Set(["f", "fc", "e", "t", "c", "fq", "fm", "de", "df", "em", "tm", "cm",
  "cf", "sf", "fs", "sd", "fu", "ft", "tf", "dd", "fip", "fir", "fic", "pert", "tmc", "notrn"])
const CARDS = new Set(["CellCard", "SurfaceCard", "DataCard", "Composition", "VerticalHeader",
  "VerticalRow", "Stray"])
const MIN_COMMENTS = 3

const indexes = new WeakMap()

/** Every card of the deck: {from, to, line, lastLine, name, num}, in order. */
function index(state) {
  const tree = syntaxTree(state)
  let ix = indexes.get(tree)
  if (ix && ix.doc === state.doc) return ix
  const cards = []
  const doc = state.doc
  tree.iterate({
    enter(n) {
      if (n.name.endsWith("Block")) return true
      if (CARDS.has(n.name)) {
        const first = doc.lineAt(n.from)
        const m = HEAD.exec(first.text)
        cards.push({from: n.from, to: n.to, line: first.number, lastLine: doc.lineAt(n.to).number,
          name: m ? m[2].toLowerCase() : "", num: m ? m[3] : "", kind: n.name})
        return false
      }
      return n.name === "Deck" || n.name === "⚠"
    },
  })
  ix = {doc: state.doc, cards, byLine: new Map(cards.map((c, i) => [c.line, i]))}
  indexes.set(tree, ix)
  return ix
}

/** The block whose fold starts on line `line` (its anchor: the title or the blank line
 * before it), when the fold hides two lines or more. */
function blockAt(state, line) {
  for (const bl of blocksOf(state)) {
    if (bl.anchorTo === line.to && state.doc.lineAt(bl.to).number - line.number >= 2) return bl
    if (bl.anchorTo > line.to) break
  }
  return null
}

/** Last card of the group starting at card i (i itself when there is no group). */
function groupEnd(cards, i) {
  const c = cards[i]
  if (c.kind !== "DataCard" || !c.num) return i
  let inGroup = null
  if (DIST.has(c.name) && c.name === "si") inGroup = d => DIST.has(d.name) && d.num === c.num
  else if (c.name === "de") inGroup = d => d.name === "df" && d.num === c.num
  else if (c.name === "f" || c.name === "fc") {
    inGroup = d => TALLY_PARTS.has(d.name) && d.num === c.num
  }
  if (!inGroup) return i
  let j = i
  while (j + 1 < cards.length && cards[j + 1].kind === "DataCard" && inGroup(cards[j + 1])) j++
  return j
}

function commentRun(state, line) {
  const doc = state.doc
  if (!COMMENT.test(line.text)) return null
  if (line.number > 1 && COMMENT.test(doc.line(line.number - 1).text)) return null  // not its start
  let last = line.number
  while (last < doc.lines && COMMENT.test(doc.line(last + 1).text)) last++
  return last - line.number + 1 >= MIN_COMMENTS ? {from: line.to, to: doc.line(last).to} : null
}

/** The fold that starts on the line [from, to], or null. */
export function mcnpFold(state, from, to) {
  const doc = state.doc
  const line = doc.lineAt(from)
  const ix = index(state)
  const bl = blockAt(state, line)
  if (bl && !ix.byLine.has(line.number)) return {from: line.to, to: bl.to}
  const i = ix.byLine.get(line.number)
  if (i !== undefined) {
    const j = groupEnd(ix.cards, i)
    const end = ix.cards[j].to
    if (doc.lineAt(end).number > line.number) return {from: line.to, to: end}
    return null
  }
  return commentRun(state, line)
}

export const mcnpFolding = [
  foldService.of(mcnpFold),
]

/** Message block and the text after the deck fold by node (they are not cards). */
export const mcnpFoldProps = foldNodeProp.add({
  "Message Post": (node, state) => {
    const first = state.doc.lineAt(node.from)
    return node.to > first.to ? {from: first.to, to: node.to} : null
  },
})
