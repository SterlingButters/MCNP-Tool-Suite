// Sections of a deck (title, cells, surfaces, materials ...) as strings:
// reading, writing, and that writing never disturbs the rest of the deck.
import {readFileSync} from "node:fs"
import {join} from "node:path"
import {check, finish, load, root, same, section} from "./_harness.mjs"

const {SECTIONS, SECTION_PROPS, sectionsOf, setSection, applySections, bannerProp, banner} = await load("sections.js")
const {DEFAULT_DECK, deckTemplate} = await load("template.js")
const {scanDeck} = await load("scan.js")
const {parser} = await load("parser.js")
const sample = readFileSync(join(root, "test/sample.inp"), "utf8")

const errors = text => { let n = 0; parser.parse(text).iterate({enter: x => { if (x.type.isError) n++ }}); return n }
const blocksOfCards = text => scanDeck(text).cards.map(c => c.block)

section("the table")
same("props", SECTION_PROPS, ["title", "cells", "surfaces", "physics", "materials", "sdef", "tallies", "variance", "termination"])
check("every banner the template writes is recognised as its section", SECTIONS.every(s => bannerProp(banner(s.banner)) === s.prop))
check("... also without trailing dashes, in any case, with extra blanks", bannerProp("c ------ cell   specification") === "cells" && bannerProp("C --- Tally Specification ---") === "tallies")
check("'c------' (no blank after the c) and plain comments are not banners", bannerProp("c------ Cell Specification ----") === null && bannerProp("c Cell Specification") === null && bannerProp("c ------ Something else ------") === null)

section("reading")
{
  const s = sectionsOf(DEFAULT_DECK)
  same("starter deck: only the title has text", Object.entries(s).filter(([, v]) => v), [["title", "Untitled MCNP deck"]])
  const filled = sectionsOf([
    "My deck", "c ------ Cell Specification ---", "1 0 -1", "2 0 1", "", "c ------ Surface Specification ---", "1 so 5", "",
    "c ------ Physics Specification ---", "mode n", "c ------ Material Specification ---", "m1 1001 1", "mt1 lwtr.10t",
    "c ------ Tally Specification ---", "f4:n 1", "e4 0.1 1", "c ------ Termination Specification ---", "nps 1e5",
  ].join("\n"))
  same("title", filled.title, "My deck")
  same("cells (the banner is not included)", filled.cells, "1 0 -1\n2 0 1")
  same("surfaces", filled.surfaces, "1 so 5")
  same("physics", filled.physics, "mode n")
  same("materials (several cards)", filled.materials, "m1 1001 1\nmt1 lwtr.10t")
  same("tallies", filled.tallies, "f4:n 1\ne4 0.1 1")
  same("a section without a banner is empty", [filled.sdef, filled.variance], ["", ""])
  same("termination", filled.termination, "nps 1e5")
  const noBanners = sectionsOf(sample)
  same("a deck without banners: the blocks are cells and surfaces", [noBanners.cells.split("\n")[1], noBanners.surfaces.split("\n")[0]], ["1  1  -1.0   -1 2 -3:4  imp:n=1 vol=10 $ inline comment", "1 so 5"])
  same("... and the data cards belong to no section", [noBanners.physics, noBanners.materials, noBanners.tallies], ["", "", ""])
}

section("writing")
{
  let t = DEFAULT_DECK
  t = setSection(t, "title", "Water sphere")
  t = setSection(t, "cells", "1 1 -1.0 -1 imp:n=1\n2 0 1 imp:n=0")
  t = setSection(t, "surfaces", "1 so 10")
  t = setSection(t, "physics", "mode n")
  t = setSection(t, "materials", "m1 1001.80c 2 8016.80c 1\nmt1 lwtr.10t")
  t = setSection(t, "sdef", "sdef pos=0 0 0 erg=14.1")
  t = setSection(t, "tallies", "f4:n 1")
  t = setSection(t, "variance", "imp:n 1 0")
  t = setSection(t, "termination", "nps 100000")
  const back = sectionsOf(t)
  same("every section reads back", back, {
    title: "Water sphere", cells: "1 1 -1.0 -1 imp:n=1\n2 0 1 imp:n=0", surfaces: "1 so 10", physics: "mode n",
    materials: "m1 1001.80c 2 8016.80c 1\nmt1 lwtr.10t", sdef: "sdef pos=0 0 0 erg=14.1", tallies: "f4:n 1", variance: "imp:n 1 0", termination: "nps 100000",
  })
  check("the banners are all still there", SECTIONS.every(s => t.includes(banner(s.banner))))
  check("the deck still parses without errors", errors(t) === 0)
  same("cards are in the blocks they were set in", [...new Set(blocksOfCards(t))], ["cell", "surface", "data"])
  same("applySections gives the same deck", applySections(DEFAULT_DECK, sectionsOf(t)), t)

  // changing one section leaves the others, byte for byte
  const t2 = setSection(t, "materials", "m1 1001 1")
  const [a, b] = [sectionsOf(t), sectionsOf(t2)]
  same("only the one section changed", SECTION_PROPS.filter(k => a[k] !== b[k]), ["materials"])
  check("the text around it is untouched", t2.replace("m1 1001 1", "m1 1001.80c 2 8016.80c 1\nmt1 lwtr.10t") === t)

  same("trailing newlines are dropped", sectionsOf(setSection(DEFAULT_DECK, "cells", "1 0 -1\n\n\n")).cells, "1 0 -1")
  same("blank lines inside are removed (a blank line would end the block)", sectionsOf(setSection(DEFAULT_DECK, "cells", "1 0 -1\n\n2 0 1")).cells, "1 0 -1\n2 0 1")
  check("... and the block structure survives", blocksOfCards(setSection(DEFAULT_DECK, "cells", "1 0 -1\n\n2 0 1\n\n\n3 0 1")).join() === "cell,cell,cell")
  same("CRLF in the value", sectionsOf(setSection(DEFAULT_DECK, "cells", "1 0 -1\r\n2 0 1")).cells, "1 0 -1\n2 0 1")
  same("a multi-line title keeps its first line", sectionsOf(setSection(DEFAULT_DECK, "title", "A\nB")).title, "A")
  same("an empty title is allowed", sectionsOf(setSection(DEFAULT_DECK, "title", "")).title, "")
  check("unknown props are ignored", setSection(DEFAULT_DECK, "nonsense", "x") === DEFAULT_DECK)
}

section("clearing")
{
  const filled = setSection(setSection(DEFAULT_DECK, "cells", "1 0 -1"), "materials", "m1 1001 1\nm2 8016 1")
  const cleared = setSection(filled, "materials", "")
  same("a cleared section is empty", sectionsOf(cleared).materials, "")
  check("... its banner stays", cleared.includes(banner("Material Specification")))
  same("... and the cells are untouched", sectionsOf(cleared).cells, "1 0 -1")
  check("clearing a banner-only section changes nothing", setSection(DEFAULT_DECK, "tallies", "") === DEFAULT_DECK)
  const noBanner = "t\n1 0 -1\n2 0 1\n\n1 so 5\n\nmode n"
  const c2 = setSection(noBanner, "cells", "")
  check("clearing a block that has no banner puts the banner in (a block cannot be empty)", c2.startsWith("t\n" + banner("Cell Specification") + "\n\n1 so 5"), JSON.stringify(c2))
}

section("sections the deck does not have yet")
{
  const base = "t\n1 0 -1\n\n1 so 5\n\nmode n\nnps 10"
  const t = setSection(base, "tallies", "f4:n 1")
  same("a data section is added at the end of the data block", t, base + "\n" + banner("Tally Specification") + "\nf4:n 1")
  same("... and reads back", sectionsOf(t).tallies, "f4:n 1")
  const withPost = base + "\n\nnotes after the deck"
  const t2 = setSection(withPost, "tallies", "f4:n 1")
  check("text after the data block stays after it", t2.endsWith("\n\nnotes after the deck") && sectionsOf(t2).tallies === "f4:n 1", JSON.stringify(t2))
  same("a missing section set to nothing is not created", setSection(base, "tallies", ""), base)

  const onlyTitle = "Just a title"
  const s = setSection(onlyTitle, "surfaces", "1 so 5")
  same("surfaces on a title-only deck also create the cell block", s, ["Just a title", banner("Cell Specification"), "", banner("Surface Specification"), "1 so 5"].join("\n"))
  check("... and parse cleanly", errors(s) === 0)
  const d = setSection(onlyTitle, "materials", "m1 1001 1")
  same("a data section on a title-only deck creates all the blocks before it", [...d.split("\n")].filter(l => l === "").length, 2)
  same("... and it reads back", sectionsOf(d).materials, "m1 1001 1")
  same("a trailing newline survives", setSection("t\n", "cells", "1 0 -1"), "t\n" + banner("Cell Specification") + "\n1 0 -1\n")
}

section("other kinds of deck")
{
  const msg = "message: o=out\n\nMy title\n" + banner("Cell Specification") + "\n1 0 -1\n\n1 so 5\n\nmode n"
  same("message block: the title is the line after it", sectionsOf(msg).title, "My title")
  same("... and sections still work", [sectionsOf(msg).cells, sectionsOf(msg).surfaces], ["1 0 -1", "1 so 5"])
  check("... writing the title keeps the message block", setSection(msg, "title", "New").startsWith("message: o=out\n\nNew\n"))
  const cont = "CONTINUE\n" + banner("Termination Specification") + "\nnps 5"
  same("CONTINUE deck: data sections work", sectionsOf(cont).termination, "nps 5")
  check("... cells and surfaces are ignored", setSection(cont, "cells", "1 0 -1") === cont && setSection(cont, "surfaces", "1 so 1") === cont)
  const blankTitle = "\n1 0 -1\n\n1 so 5\n\nmode n"
  same("blank title", [sectionsOf(blankTitle).title, sectionsOf(blankTitle).cells], ["", "1 0 -1"])
  const crlf = deckTemplate().replace(/\n/g, "\r\n")
  const w = setSection(crlf, "cells", "1 0 -1\n2 0 1")
  check("CRLF deck stays CRLF", !/[^\r]\n/.test(w), JSON.stringify(w.slice(0, 120)))
  same("... and reads back", sectionsOf(w).cells, "1 0 -1\n2 0 1")
  same("an empty editor, an empty section: nothing happens", setSection("", "cells", ""), "")
}

section("writing back what was read changes nothing")
{
  const filled = applySections(DEFAULT_DECK, {title: "T", cells: "1 0 -1", surfaces: "1 so 1", materials: "m1 1001 1", tallies: "f4:n 1\nfc4 flux"})
  const decks = {
    "starter deck": DEFAULT_DECK, "filled starter deck": filled, "sample (no banners)": sample,
    "CRLF": filled.replace(/\n/g, "\r\n"), "trailing text": filled + "\n\nnotes", "no trailing newline": filled.trimEnd(),
    "message": "message: x\n\nt\n" + banner("Cell Specification") + "\n1 0 -1\n\n1 so 5\n\nmode n", "blank title": "\n1 0 -1\n\n1 so 5\n\nmode n",
    "comments between cards": "t\n1 0 -1\nc a comment\n2 0 1\n\n1 so 5\n\nmode n",
  }
  for (const [name, text] of Object.entries(decks)) {
    const read = sectionsOf(text)
    const bad = SECTION_PROPS.filter(k => setSection(text, k, read[k]) !== text)
    check(`${name}: setSection(sectionsOf) is the identity (${bad.join(",") || "all props"})`, bad.length === 0)
    check(`${name}: applySections(sectionsOf) is the identity`, applySections(text, read) === text)
  }
}

finish("sections")
