// Block delimiters (drawn above the cell, surface and data blocks, not part of the text)
// and the block folds that keep them in view.
import {EditorState} from "@codemirror/state"
import {foldable} from "@codemirror/language"
import {check, finish, load, same, section} from "./_harness.mjs"

const {mcnp} = await load("language.js")
const {deckBlocks, blockField} = await load("delimiters.js")
const {DEFAULT_DECK} = await load("template.js")

const stateOf = doc => EditorState.create({doc, extensions: [mcnp()]})
/** The blocks as [name, anchor line, first line, last line]. */
const lines = state => state.field(blockField).blocks.map(b => [
  b.name, b.anchorTo < 0 ? 0 : state.doc.lineAt(b.anchorTo).number,
  state.doc.lineAt(b.from).number, state.doc.lineAt(b.to).number])
const widgets = state => {
  const out = []
  state.field(blockField).deco.between(0, state.doc.length, (from, to, d) => {
    out.push([state.doc.lineAt(from).number, d.spec.block, d.spec.side, d.spec.widget.name])
  })
  return out
}

const DECK = [
  "Sphere",                 // 1
  "1 1 -1 -1 imp:n=1",      // 2
  "c a comment",            // 3
  "2 0 1 imp:n=0",          // 4
  "",                       // 5
  "1 so 10",                // 6
  "2 so 50",                // 7
  "",                       // 8
  "mode n",                 // 9
  "nps 10",                 // 10
  "",                       // 11
].join("\n")

section("where the blocks are")
{
  const s = stateOf(DECK)
  same("three blocks, each after its anchor line", lines(s), [["cell", 1, 2, 4], ["surface", 5, 6, 7], ["data", 8, 9, 10]])
  same("one block widget per block, after the anchor line", widgets(s),
    [[1, true, 1, "cell"], [5, true, 1, "surface"], [8, true, 1, "data"]])
  check("the deck text is unchanged", s.doc.toString() === DECK)

  const msg = stateOf("message: o=out\n\nTitle\n1 0 -1\n\n1 so 1\n\nnps 1\n")
  same("a message block comes before the title", lines(msg), [["cell", 3, 4, 4], ["surface", 5, 6, 6], ["data", 7, 8, 8]])
  same("a restart deck has a data block only", lines(stateOf("continue\nnps 20\nprint\n")), [["data", 1, 2, 3]])
  same("several blank lines are one separator; the last one anchors", lines(stateOf("t\n1 0 -1\n\n\n1 so 1\n")),
    [["cell", 1, 2, 2], ["surface", 4, 5, 5]])
  same("text after the data block is not a block", lines(stateOf("t\n1 0 -1\n\n1 so 1\n\nnps 1\n\nnotes here\n")).map(b => b[0]),
    ["cell", "surface", "data"])
  same("a title alone: no blocks", lines(stateOf("t\n")), [])
  same("comment-only blocks (the starter deck) get delimiters too",
    lines(stateOf(DEFAULT_DECK)).map(b => b[0]), ["cell", "surface", "data"])
}

section("folding a block keeps its delimiter in view")
{
  const s = stateOf(DECK)
  const at = n => foldable(s, s.doc.line(n).from, s.doc.line(n).to)
  const range = n => { const r = at(n); return r && [s.doc.lineAt(r.from).number, r.from === s.doc.line(n).to, s.doc.lineAt(r.to).number] }
  same("the cell block folds from the end of the title", range(1), [1, true, 4])
  same("the surface block from the end of the blank line before it", range(5), [5, true, 7])
  same("the data block likewise", range(8), [8, true, 10])
  // a fold starting at the anchor line's end comes after the delimiter (side > 0 widgets
  // at that position are drawn before a non-inclusive replace starting there)
  check("each delimiter sits where its block's fold starts",
    widgets(s).every(([line, , side]) => side > 0 && at(line) && at(line).from === s.doc.line(line).to))
  const one = stateOf("t\n1 0 -1\n\n1 so 1\n\nnps 1\n")
  check("a block of one line offers no block fold", foldable(one, 0, 1) === null)
}

section("edits")
{
  let s = stateOf(DECK)
  const typed = (st, from, insert, to = from) => st.update({changes: {from, to, insert}}).state
  // typing inside a card: positions map, nothing is recomputed
  const pos = s.doc.line(6).to
  const s2 = typed(s, pos, "  $ outer")
  same("typing in a card keeps the blocks", lines(s2), lines(s))
  check("... the field maps its positions", s2.field(blockField).blocks[1].to === s.field(blockField).blocks[1].to + 9)
  // typing in a blank separator joins two blocks
  const s3 = typed(s, s.doc.line(5).from, "x")
  same("typing into a separator line merges blocks", lines(s3).map(b => b[0]), ["cell", "surface"])
  const s4 = typed(s3, s3.doc.line(5).from, "", s3.doc.line(5).from + 1)
  same("... and deleting it splits them again", lines(s4), lines(s))
  // random edits: the mapped field always equals a fresh computation
  let seed = 7
  const rnd = n => { seed = (seed * 1103515245 + 12345) & 0x7fffffff; return seed % n }
  const pieces = ["x", " ", "\n", "", "c ", "1 so 2", "\n\n"]
  let ok = true, st = s
  for (let k = 0; k < 400 && ok; k++) {
    const len = st.doc.length
    const from = rnd(len + 1), to = Math.min(len, from + rnd(3))
    st = typed(st, from, pieces[rnd(pieces.length)], to)
    const fresh = deckBlocks(st.doc)
    ok = JSON.stringify(fresh) === JSON.stringify(st.field(blockField).blocks)
    if (!ok) console.log("       after", JSON.stringify(st.doc.toString()))
  }
  check("400 random edits: the field always matches the text", ok)
}

finish("delimiters")
