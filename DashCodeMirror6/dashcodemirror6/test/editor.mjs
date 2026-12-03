// The pieces that need the real CodeMirror packages: language support on a
// live EditorState, and the diagnostics that read the syntax tree.
import {EditorState} from "@codemirror/state"
import {ensureSyntaxTree} from "@codemirror/language"
import {check, finish, load, loadEditor, section} from "./_harness.mjs"

const {mcnp} = await load("language.js")
const {strayDiagnostics} = await load("lint.js")
const {DEFAULT_DECK} = await load("template.js")
const {columnLimit} = await loadEditor("columns.js")

const stateOf = doc => EditorState.create({doc, extensions: [mcnp()]})
const errorsIn = state => { let n = 0; ensureSyntaxTree(state, state.doc.length, 5000).iterate({enter: x => { if (x.type.isError) n++ }}); return n }

section("starter deck in an editor state")
{
  const s = stateOf(DEFAULT_DECK)
  check("tree covers the whole starter deck", ensureSyntaxTree(s, s.doc.length, 5000).length === DEFAULT_DECK.length)
  check("no error nodes", errorsIn(s) === 0)
  check("no 'unrecognized syntax' notes", strayDiagnostics(s).length === 0)
}

section("unrecognized syntax is reported, softly")
{
  const strays = strayDiagnostics(stateOf("t\n1 0 -1\n??? weird 1 2\n\n1 so 5\n\nmode n"))
  check("a stray card gives one info note", strays.length === 1 && strays[0].severity === "info" && /Unrecognized syntax "\?\?\?"/.test(strays[0].message), JSON.stringify(strays))
  const c = strayDiagnostics(stateOf(DEFAULT_DECK.replace(/^c /gm, "c")))
  check("'c------' gets the comment-card hint", c.length > 0 && c.every(d => /not a comment card/.test(d.message)), JSON.stringify(c.slice(0, 1)))
}

section("READ in the cell and surface blocks is a card, not unrecognized")
{
  const deck = "t\n1 0 -1 imp:n=1\nREAD file=repeated noecho\n2 0 1 imp:n=0\n\n1 so 5\nread file=s\n\nREAD file=materials noecho\nmode n"
  const s = stateOf(deck)
  check("no error nodes", errorsIn(s) === 0)
  check("nothing is reported as unrecognized", strayDiagnostics(s).length === 0, JSON.stringify(strayDiagnostics(s)))
}

section("decks with more than three blocks")
{
  const deck = ["t", "1 0 -1", "", "1 so 5", "", "mode n", "", "extra 1", "", "extra 2", "", "extra 3"].join("\n")
  const s = stateOf(deck)
  check("tree covers the whole deck", ensureSyntaxTree(s, s.doc.length, 5000).length === deck.length)
  check("no error nodes", errorsIn(s) === 0)
  check("nothing is reported as unrecognized", strayDiagnostics(s).length === 0)
}

section("column limit")
{
  const MAX = 10
  const state = doc => EditorState.create({doc, extensions: [columnLimit({max: MAX})]})
  const type = (s, from, text, to = from, event = "input.type") => s.update({changes: {from, to, insert: text}, userEvent: event}).state.doc.toString()
  const ten = "0123456789"
  check("typing within the limit is accepted", type(state("abc"), 3, "d") === "abcd")
  check("typing the last allowed column is accepted", type(state("012345678"), 9, "9") === ten)
  check("typing past the limit is refused", type(state(ten), 10, "x") === ten)
  check("... also in the middle of a full line", type(state(ten), 4, "x") === ten)
  check("... only the line being typed in matters", type(state("short\n" + ten + "\nshort"), 5, "!") === "short!\n" + ten + "\nshort")
  check("a tab counts as up to 8 columns", type(state("ab"), 2, "\t") === "ab\t" && type(state("abcdefgh"), 8, "\t") === "abcdefgh")
  check("deleting is always allowed, even in a line that is too long", type(state("x".repeat(20)), 15, "", 16) === "x".repeat(19))
  check("a replacement that shrinks the line is allowed", type(state("x".repeat(20)), 0, "y", 5) === "y" + "x".repeat(15))
  check("Enter inside a long line splits it", type(state("x".repeat(30)), 12, "\n") === "x".repeat(12) + "\n" + "x".repeat(18))
  check("paste is not blocked", type(state(ten), 10, "abcdef", 10, "input.paste") === ten + "abcdef")
  check("changes from code are not blocked", state(ten).update({changes: {from: 10, insert: "abc"}}).state.doc.toString() === ten + "abc")
  check("max 0 turns the limit off", EditorState.create({doc: ten, extensions: [columnLimit({max: 0})]}).update({changes: {from: 10, insert: "x"}, userEvent: "input.type"}).state.doc.toString() === ten + "x")
  check("enforce: false only shows the ruler", EditorState.create({doc: ten, extensions: [columnLimit({max: MAX, enforce: false})]}).update({changes: {from: 10, insert: "x"}, userEvent: "input.type"}).state.doc.toString() === ten + "x")
}

finish("editor")
