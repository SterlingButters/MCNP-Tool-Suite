// The parser-free engine (scan, context, completion, hover, diagnostics) on
// decks with unusual layouts: none of it may throw, whatever the text.
import {readFileSync} from "node:fs"
import {join} from "node:path"
import {check, finish, load, root, same, section} from "./_harness.mjs"

const {scanDeck, columnsOf, indexPastColumn} = await load("scan.js")
const {diagnose} = await load("diagnose.js")
const {describeAt} = await load("describe.js")
const {suggest} = await load("suggest.js")
const {SURFACE_TYPES} = await load("vocab.js")

const sample = readFileSync(join(root, "test/sample.inp"), "utf8")
const messages = text => diagnose(text, scanDeck(text)).map(d => d.message)

section("diagnostics")
const ok = ["title", "1 1 -1 -1", "2 0 1", "", "1 so 5", "", "m1 1001 1", "mode n", ""].join("\n")
same("clean deck has no diagnostics", messages(ok), [])
check("undefined surface is reported", messages(["t", "1 0 -9", "", "1 so 5", "", "mode n"].join("\n")).some(m => /9/.test(m)))
check("duplicate cell is reported", messages(["t", "1 0 -1", "1 0 -1", "", "1 so 5", "", "mode n"].join("\n")).some(m => /uplicate|twice|already/i.test(m)))

section("line width")
{
  const wide = (n, pre = "c ") => pre + "x".repeat(n - pre.length)
  const long = (text, o) => diagnose(text, scanDeck(text), o).filter(d => /columns/.test(d.message))
  const deck = line => ["t", line, "", "1 so 5", "", "mode n"].join("\n")
  same("128 columns is fine", long(deck(wide(128))), [])
  const over = long(deck(wide(129)))
  check("129 columns is an error", over.length === 1 && over[0].severity === "error", JSON.stringify(over))
  check("... marked from the first column past the limit", over[0].from === "t\n".length + 128 && over[0].to === "t\n".length + 129)
  check("the title line counts too", long(wide(129) + "\n1 0 -1\n\n1 so 5\n\nmode n").length === 1)
  check("a tab counts up to 8 columns", long(deck("c\t" + "x".repeat(120))).length === 0 && long(deck("c\t" + "x".repeat(121))).length === 1)
  check("... wherever it is (126 characters, 129 columns)", long(deck("c " + "x".repeat(10) + "\t" + "x".repeat(113))).length === 1)
  same("columnsOf", [columnsOf(""), columnsOf("abc"), columnsOf("\t"), columnsOf("ab\tc"), columnsOf("\t\t")], [0, 3, 8, 9, 16])
  same("indexPastColumn", [indexPastColumn("abcdef", 4), indexPastColumn("abc", 4), indexPastColumn("\tab", 8)], [4, 3, 1])
  check("maxColumns: 120 flags 121", long(deck(wide(121)), {maxColumns: 120}).length === 1 && long(deck(wide(120)), {maxColumns: 120}).length === 0)
  check("maxColumns: null turns it off", long(deck(wide(300)), {maxColumns: null}).length === 0)
  check("text after the data block is not checked", long(["t", "1 0 -1", "", "1 so 5", "", "mode n", "", wide(300)].join("\n")).length === 0)
}

section("decks with extra blocks and odd text must not break anything")
const decks = {
  "five blocks": ["t", "1 0 -1", "", "1 so 1", "", "mode n", "", "extra one", "", "extra two", "", "extra three"].join("\n"),
  "only a title": "just a title",
  "empty": "",
  "blank lines only": "\n\n\n\n",
  "unknown cards everywhere": ["t", "??? 1", "", "@@@", "", "$$$", "", "~~~"].join("\n"),
  "CONTINUE": ["CONTINUE", "nps 5", "", "tail"].join("\n"),
  "CRLF": sample.replace(/\n/g, "\r\n"),
  "sample": sample,
}
for (const [name, text] of Object.entries(decks)) {
  let err = null
  try {
    const scan = scanDeck(text)
    diagnose(text, scan)
    for (let pos = 0; pos <= text.length; pos++) { describeAt(text, pos, scan); suggest(text, pos, {explicit: true}, scan) }
  } catch (e) { err = e }
  check(`${name}: scan, diagnose, hover and completion all run`, err === null, err && err.stack)
}

section("text after the third block is ignored, not an error")
{
  const text = decks["five blocks"]
  const scan = scanDeck(text)
  check("extra blocks are classed as post", scan.blockOfLine.includes("post"))
  check("no diagnostics other than the (info) trailing text note", diagnose(text, scan).every(d => d.severity !== "error"))
}

section("CONTINUE decks")
{
  const scan = scanDeck(decks.CONTINUE)
  check("the first block after CONTINUE is the data block", scan.blockOfLine[1] === "data", String(scan.blockOfLine))
}

section("vocabulary")
for (const t of ["x", "y", "z", "so", "px", "rpp", "rcc", "c/z"]) check(`surface type ${t}`, t in SURFACE_TYPES)

finish("engine")
