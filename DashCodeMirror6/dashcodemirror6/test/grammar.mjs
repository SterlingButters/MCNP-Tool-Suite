// The compiled Lezer parser: structure, token roles, robustness.
import {readFileSync} from "node:fs"
import {join} from "node:path"
import {check, finish, load, root, same, section} from "./_harness.mjs"

const {parser} = await load("parser.js")
const {TreeFragment} = await import("@lezer/common")
const sample = readFileSync(join(root, "test/sample.inp"), "utf8")

const errors = tree => { const out = []; tree.iterate({enter: n => { if (n.type.isError) out.push([n.from, n.to]) }}); return out }
const names = tree => { const s = new Set(); tree.iterate({enter: n => { s.add(n.name) }}); return s }

/** The leaf tokens of line `n` (1-based) as "text:Node"; bare punctuation ( ) = : # is left out. */
function leaves(text, n) {
  const tree = parser.parse(text)
  let from = 0
  for (let i = 1; i < n; i++) from = text.indexOf("\n", from) + 1
  let to = text.indexOf("\n", from); if (to < 0) to = text.length
  const out = []
  tree.iterate({from, to, enter(node) {
    if (!node.node.firstChild && node.to > node.from && node.from >= from && node.to <= to && node.name !== "space" && !/^[()=:#]$/.test(node.name)) {
      out.push(`${text.slice(node.from, node.to)}:${node.name}`)
    }
  }})
  return out
}

section("sample deck")
check("sample deck parses without error nodes", errors(parser.parse(sample)).length === 0, JSON.stringify(errors(parser.parse(sample))))
const top = names(parser.parse(sample))
for (const n of ["Title", "CellBlock", "SurfaceBlock", "DataBlock", "Post", "CellCard", "SurfaceCard", "DataCard", "Composition", "Union", "Complement", "Comment"]) {
  check(`sample has a ${n} node`, top.has(n))
}

section("each kind of number has its own node")
same("cell card: ids, density, senses, union", leaves(sample, 3).slice(0, 9),
  ["1:CellNumber", "1:MaterialNumber", "-1.0:Density", "-:SenseNeg", "1:SurfaceId", "2:SurfaceId", "-:SenseNeg", "3:SurfaceId", "::UnionOp"])
same("cell card: complement of a cell and of a group", leaves(sample, 4).slice(7, 13),
  ["#:ComplementOp", "1:CellRef", "#:ComplementOp", "3:SurfaceId", "-:SenseNeg", "4:SurfaceId"])
same("void cell and +sense", leaves(sample, 5).slice(0, 5), ["3:CellNumber", "0:VoidMaterial", "+:SensePos", "1:SurfaceId", "-:SenseNeg"])
same("LIKE n BUT", leaves(sample, 6).slice(0, 6), ["4:CellNumber", "like:Like", "1:CellRef", "but:But", "mat:CellKey", "3:Number"])
same("continuation line is still geometry", leaves(sample, 8).slice(0, 2), ["3:SurfaceId", "imp:CellKey"])
same("surface card with transform", leaves(sample, 13), ["2:SurfaceNumber", "1:TransformNumber", "px:SurfaceType", "3.0:Number"])
same("reflecting surface", leaves(sample, 14).slice(0, 3), ["*:Prefix", "3:SurfaceNumber", "pz:SurfaceType"])
same("macrobody", leaves(sample, 15).slice(0, 2), ["4:SurfaceNumber", "rpp:MacrobodyType"])
same("X/Y/Z surfaces by points", leaves(sample, 16).slice(0, 2), ["5:SurfaceNumber", "x:SurfaceType"])
same("mn card", leaves(sample, 21), ["m:CompositionCard", "1:MaterialId", "1001.80c:LibraryId", "2:FractionNumber", "8016.80c:LibraryId", "1:FractionNumber", "nlib:ParamName", "80c:LibraryId"])
same("ZAID without a library", leaves(sample, 22).slice(2, 6), ["1000:ZaidNumber", "-0.5:FractionNumber", "8016:ZaidNumber", "-0.5:FractionNumber"])
same("source distribution cards", leaves(sample, 25).slice(0, 3), ["si:SourceCard", "1:DistId", "h:EnumValue"])
same("sdef refers to a distribution", leaves(sample, 24).slice(5, 7), ["erg:ParamName", "d1:DistRef"])
same("tally card", leaves(sample, 27).slice(0, 3), ["f:TallyCard", "4:TallyId", "n:ParticleList"])
same("shorthand", leaves(sample, 29).slice(-3), ["2ilog:Shorthand", "20:Number", "4r:Shorthand"])
same("vertical format header", leaves(sample, 33).slice(0, 3), ["#:VerticalMark", "imp:VarianceCard", "n:ParticleList"])
same("fc cards keep free text", leaves(sample, 28).slice(0, 3), ["fc:LabelCard", "4:CardId", "neutron flux in cells:FreeText"])

section("parameter-study placeholders")
const study = ["study", "1 1 -{rho} -1 imp:n=1", "2 0 1 imp:n={imp}", "", "1 so {r:.3f}", "",
               "m1 1001 {f}", "c {{literal}} stays a comment", "nps {n}"].join("\n")
check("a deck with placeholders parses without error nodes", errors(parser.parse(study)).length === 0,
      JSON.stringify(errors(parser.parse(study))))
same("placeholder as a density", leaves(study, 2).slice(0, 3), ["1:CellNumber", "1:MaterialNumber", "-{rho}:Placeholder"])
same("placeholder as a surface parameter", leaves(study, 5), ["1:SurfaceNumber", "so:SurfaceType", "{r:.3f}:Placeholder"])
same("placeholder as a fraction", leaves(study, 7).slice(-1), ["{f}:Placeholder"])
same("placeholder as a value", leaves(study, 9).slice(-1), ["{n}:Placeholder"])
check("{{literal}} is not one", !leaves(study, 8).some(l => l.endsWith(":Placeholder")))

section("deck layout")
const deckWith = (...parts) => parts.join("\n")
const deep = deckWith("t", "1 0 -1", "", "1 so 1", "", "nps 1", "", "after 1", "", "after 2", "", "after 3", "", "and more")
check("more than three blank-line blocks: no errors", errors(parser.parse(deep)).length === 0)
check("... and the whole text is covered", parser.parse(deep).length === deep.length)
const cont = deckWith("CONTINUE", "nps 100", "print")
check("CONTINUE deck parses without errors", errors(parser.parse(cont)).length === 0)
check("CONTINUE title is its own node", names(parser.parse(cont)).has("ContinueTitle"))
const msg = deckWith("message: o=out", "", "title", "1 0 -1", "", "1 so 1", "", "nps 1")
check("message block", names(parser.parse(msg)).has("Message") && errors(parser.parse(msg)).length === 0)
const blankTitle = deckWith("", "1 0 -1", "", "1 so 1", "", "nps 1")
check("blank title line", errors(parser.parse(blankTitle)).length === 0)
for (const nl of ["\n", "\r\n"]) {
  const t = sample.replace(/\n/g, nl)
  check(`line endings ${JSON.stringify(nl)} give no errors`, errors(parser.parse(t)).length === 0)
}

section("starter deck")
{
  const {DEFAULT_DECK, deckTemplate, banner} = await load("template.js")
  const lines = DEFAULT_DECK.split("\n")
  check("starter deck parses without errors", errors(parser.parse(DEFAULT_DECK)).length === 0)
  check("... and the tree covers all of it", parser.parse(DEFAULT_DECK).length === DEFAULT_DECK.length)
  check("every banner is a comment card ('c' + blank, manual 4.4.3)", lines.slice(1).filter(Boolean).every(l => /^c /.test(l)))
  check("lines fit in 80 columns (MCNP5)", lines.every(l => l.length <= 80))
  check("exactly two blank lines: cells | surfaces | data", lines.slice(0, -1).filter(l => l === "").length === 2)
  check("banner() pads to the width", banner("X", 40).length === 40 && banner("X").length === 80)
  const custom = deckTemplate({title: "T", sections: {data: ["A", "B"]}})
  check("deckTemplate: custom data banners, default cell and surface banners", /^T\nc -+ Cell Specification/.test(custom.replace(/ -+\n/g, " -\n")) && custom.includes(" A -") && custom.includes(" B -"))
  check("deckTemplate: still exactly two blank lines", custom.split("\n").slice(0, -1).filter(l => l === "").length === 2)

  // The starter deck has empty blocks; cards typed into any one of them must
  // be read as that block's kind of card, whatever the blocks before it hold.
  const typed = (after, ...add) => { const i = lines.findIndex(l => l.includes(after)); return [...lines.slice(0, i + 1), ...add, ...lines.slice(i + 1)].join("\n") }
  const kinds = text => { const out = []; parser.parse(text).iterate({enter(n) { if (/^(CellNumber|SurfaceNumber|SurfaceType|CompositionCard|SourceCard|TallyCard|PhysicsCard|ControlCard)$/.test(n.name)) out.push(n.name) }}); return out }
  same("a surface typed under the surface banner", kinds(typed("Surface Specification", "1 so 5")), ["SurfaceNumber", "SurfaceType"])
  same("a material typed under the material banner", kinds(typed("Material Specification", "m1 1001 1")), ["CompositionCard"])
  same("a tally typed under the tally banner", kinds(typed("Tally Specification", "f4:n 1")), ["TallyCard"])
  same("cards in all three blocks",
    kinds(typed("Termination Specification", "nps 100").replace(/(Cell Specification.*)\n/, "$1\n1 0 -1\n").replace(/(Surface Specification.*)\n/, "$1\n1 so 5\n")),
    ["CellNumber", "SurfaceNumber", "SurfaceType", "ControlCard"])
  check("typing over the title keeps everything else", errors(parser.parse(["My deck", ...lines.slice(1)].join("\n"))).length === 0)
  const bad = DEFAULT_DECK.replace(/^c /gm, "c")
  check("'c------' (no blank after the c) is not a comment card: it is reported", names(parser.parse(bad)).has("Stray"))
}

section("empty and comment-only blocks")
{
  const kinds = text => { const out = []; parser.parse(text).iterate({enter(n) { if (/^(SurfaceType|CompositionCard)$/.test(n.name)) out.push(n.name) }}); return out }
  same("comment-only cell and surface blocks", kinds("t\nc cells\n\nc surfaces\n\nm1 1001 1"), ["CompositionCard"])
  same("a surface card after a comment-only cell block", kinds("t\nc cells\n\n1 so 5\n\nm1 1001 1"), ["SurfaceType", "CompositionCard"])
  same("a blank line right after the title is not a block break", kinds("t\n\n1 0 -1\n\n1 so 5\n\nm1 1001 1"), ["SurfaceType", "CompositionCard"])
  check("CONTINUE deck with only comments before the blank", errors(parser.parse("CONTINUE\nc x\n\ntail")).length === 0)
}

section("the parser and scan.js agree on which block a card is in")
{
  const {scanDeck} = await load("scan.js")
  const {DEFAULT_DECK} = await load("template.js")
  const L = DEFAULT_DECK.split("\n")
  const under = (after, ...add) => { const i = L.findIndex(l => l.includes(after)); return [...L.slice(0, i + 1), ...add, ...L.slice(i + 1)] }
  const decks = {
    sample,
    "starter deck with a card in every block": under("Termination Specification", "nps 100").flatMap(l => l.includes("Cell Spec") ? [l, "1 0 -1"] : l.includes("Surface Spec") ? [l, "1 so 5"] : [l]).join("\n"),
    "banner-only cell block, cards after": under("Surface Specification", "1 so 5").join("\n"),
    "blank line after the title": "t\n\n1 0 -1\n\n1 so 5\n\nmode n",
    "two blank lines between blocks": "t\n1 0 -1\n\n\n1 so 5\n\n\nmode n",
    "message block": "message: o=x\n\ntitle\n1 0 -1\n\n1 so 5\n\nmode n",
    "message block and a blank line after the title": "message: o=x\n\ntitle\n\n1 0 -1\n\n1 so 5\n\nmode n",
    "blank title": "\n1 0 -1\n\n1 so 5\n\nmode n",
    "CONTINUE": "CONTINUE\nnps 5\nprint\n\ntail",
    "CONTINUE, blank line first": "CONTINUE\n\nnps 5",
    "five blocks": "t\n1 0 -1\n\n1 so 5\n\nmode n\n\nx 1\n\ny 2",
  }
  const BLOCK_NODE = {CellBlock: "cell", SurfaceBlock: "surface", DataBlock: "data", Post: "post"}
  for (const [name, text] of Object.entries(decks)) {
    const scan = scanDeck(text)
    const tree = parser.parse(text)
    const bad = []
    for (const card of scan.cards) {
      const pos = scan.lines[card.startLine].from + (scan.lines[card.startLine].text.search(/\S/))
      let node = tree.resolveInner(pos, 1), found = null
      for (; node; node = node.parent) if (BLOCK_NODE[node.name]) { found = BLOCK_NODE[node.name]; break }
      if (found !== card.block) bad.push(`line ${card.startLine + 1}: scan says ${card.block}, parser says ${found}`)
    }
    check(`${name}`, bad.length === 0, bad.join("; "))
  }
}

section("unrecognized syntax is kept, not dropped")
const weird = deckWith("title", "c cell", "1 0 -1", "??? weird 1 2", "foo bar", "", "1 so 5", "@@@ x", "", "m1 1001 1", "zzz 1 2", "xx", "", "tail")
const wt = parser.parse(weird)
check("whole text is covered by the tree", wt.length === weird.length)
check("unknown cards become Stray / UnknownCard nodes", names(wt).has("Stray") && names(wt).has("UnknownCard"))
same("valid cards around them are still recognized", leaves(weird, 3).slice(0, 2), ["1:CellNumber", "0:VoidMaterial"])
same("... in every block", [leaves(weird, 7)[1], leaves(weird, 10)[0]], ["so:SurfaceType", "m:CompositionCard"])

section("robustness")
let seed = 7
const rnd = () => (seed = (seed * 1664525 + 1013904223) >>> 0) / 2 ** 32
const pieces = ["\n", "\n\n", " ", "     ", "$", "&", "(", ")", ":", "#", "=", "-", "+", "*", ".", "c ", "0", "1", "9", "e", "d", "m", "j", "r", "x", "z", "_", "é", "\t", "@", "%", "'", "\"", "\r\n", "imp:n=", "fill=", "like", "but"]
let broken = 0, mismatch = 0, text = sample, tree = parser.parse(text)
for (let i = 0; i < 400; i++) {
  const from = Math.floor(rnd() * (text.length + 1))
  const to = Math.min(text.length, from + (rnd() < 0.5 ? 0 : Math.floor(rnd() * 10)))
  const ins = rnd() < 0.2 ? "" : pieces[Math.floor(rnd() * pieces.length)]
  const next = text.slice(0, from) + ins + text.slice(to)
  try {
    const frags = TreeFragment.applyChanges(TreeFragment.addTree(tree), [{fromA: from, toA: to, fromB: from, toB: from + ins.length}])
    const inc = parser.parse(next, frags), fresh = parser.parse(next)
    if (inc.length !== next.length || fresh.length !== next.length) broken++
    if (inc.toString() !== fresh.toString()) mismatch++
    tree = fresh; text = next
  } catch (e) { broken++; console.log(e.stack) }
  if (i % 40 === 39) { text = sample; tree = parser.parse(text) } // keep the text from drifting into noise
}
check("400 random edits: parser never throws or loses text", broken === 0, `${broken} problems`)
check("400 random edits: incremental parse equals a fresh parse", mismatch === 0, `${mismatch} mismatches`)

section("compiled parser is current")
try {
  const {buildParserFile} = await import("@lezer/generator")
  const src = readFileSync(join(root, "src/lib/mcnp/mcnp.grammar"), "utf8")
  const out = buildParserFile(src, {fileName: join(root, "src/lib/mcnp/mcnp.grammar"), moduleStyle: "es", includeNames: true})
  check("parser.js matches mcnp.grammar", out.parser === readFileSync(join(root, "src/lib/mcnp/parser.js"), "utf8"), "run `npm run build:grammar`")
  check("parser.terms.js matches mcnp.grammar", out.terms === readFileSync(join(root, "src/lib/mcnp/parser.terms.js"), "utf8"), "run `npm run build:grammar`")
} catch (e) {
  if (e && (e.code === "ERR_MODULE_NOT_FOUND" || /Cannot find/.test(String(e.message)))) console.log("  (skipped: @lezer/generator is not installed)")
  else check("grammar compiles", false, String(e && e.message))
}

finish("grammar")
