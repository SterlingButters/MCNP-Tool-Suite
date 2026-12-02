// Colour roles: the themes must give each role its own colour, and the
// highlighter must apply them to the right tokens. Needs the CodeMirror
// packages from node_modules (they are imported by theme.js).
import {readFileSync} from "node:fs"
import {join} from "node:path"
import {highlightTree} from "@lezer/highlight"
import {check, finish, load, root, same, section} from "./_harness.mjs"

const {parser} = await load("parser.js")
const {mcnpTags, mcnpHighlighting} = await load("highlight.js")
const {mcnpDarkStyle, mcnpLightStyle} = await load("theme.js")
const sample = readFileSync(join(root, "test/sample.inp"), "utf8")

const colorOf = (style, tag) => {
  const spec = style.specs.find(s => [].concat(s.tag).includes(tag))
  return spec && spec.color
}

section("every MCNP tag is styled in both themes")
for (const [themeName, style] of [["dark", mcnpDarkStyle], ["light", mcnpLightStyle]]) {
  const missing = Object.entries(mcnpTags).filter(([, tag]) => !colorOf(style, tag)).map(([name]) => name)
  check(`${themeName}: no unstyled tag`, missing.length === 0, missing.join(", "))
}

section("the roles that share a cell card get different colours")
const roles = ["cellDef", "surfaceDef", "surfaceRef", "materialId", "voidMaterial", "density", "senseNeg", "sensePos", "unionOp", "complementOp", "transformId", "tallyId", "zaid", "fraction"]
for (const [themeName, style] of [["dark", mcnpDarkStyle], ["light", mcnpLightStyle]]) {
  const pair = (a, b) => check(`${themeName}: ${a} differs from ${b}`, colorOf(style, mcnpTags[a]) !== colorOf(style, mcnpTags[b]), `${colorOf(style, mcnpTags[a])}`)
  for (const [a, b] of [
    ["cellDef", "surfaceDef"], ["cellDef", "materialId"], ["cellDef", "surfaceRef"], ["surfaceDef", "materialId"],
    ["materialId", "density"], ["materialId", "surfaceRef"], ["materialId", "voidMaterial"], ["density", "surfaceRef"],
    ["senseNeg", "sensePos"], ["senseNeg", "surfaceRef"], ["sensePos", "surfaceRef"], ["unionOp", "surfaceRef"],
    ["senseNeg", "unionOp"], ["sensePos", "unionOp"], ["cellDef", "density"], ["zaid", "fraction"],
  ]) pair(a, b)
  const all = roles.map(r => colorOf(style, mcnpTags[r]))
  check(`${themeName}: ${new Set(all).size} distinct colours among ${roles.length} number roles`, new Set(all).size >= roles.length - 2, all.join(" "))
}

section("tokens in the sample get the role colours")
const hl = parser.configure({props: [mcnpHighlighting]})
function classAt(style, text, pos) {
  let found = null
  highlightTree(hl.parse(text), style, (from, to, cls) => { if (from <= pos && pos < to) found = cls })
  return found
}
const lineStart = n => { let p = 0; for (let i = 1; i < n; i++) p = sample.indexOf("\n", p) + 1; return p }
for (const [themeName, style] of [["dark", mcnpDarkStyle], ["light", mcnpLightStyle]]) {
  const l3 = lineStart(3), l12 = lineStart(12)
  const cell = classAt(style, sample, l3)                               // 1 (cell number)
  const mat = classAt(style, sample, l3 + sample.slice(l3).indexOf(" 1 ") + 1)  // 1 (material)
  const surfDef = classAt(style, sample, l12)                           // 1 (surface number)
  const neg = classAt(style, sample, l3 + sample.slice(l3).indexOf("-1 2") )     // - sense
  const ref = classAt(style, sample, l3 + sample.slice(l3).indexOf("-1 2") + 1)  // 1 surface in cell
  check(`${themeName}: all five tokens are highlighted`, [cell, mat, surfDef, neg, ref].every(Boolean), JSON.stringify([cell, mat, surfDef, neg, ref]))
  check(`${themeName}: cell id, material, surface def, sense and surface ref all differ`, new Set([cell, mat, surfDef, neg, ref]).size === 5, JSON.stringify([cell, mat, surfDef, neg, ref]))
}

section("no token is left unstyled")
{
  const unstyled = new Set()
  const tree = hl.parse(sample)
  const styled = []
  highlightTree(tree, mcnpDarkStyle, (from, to) => styled.push([from, to]))
  tree.iterate({enter(n) {
    if (n.node.firstChild || n.to <= n.from || /^[()]$/.test(n.name) || n.name === "space") return
    if (!styled.some(([f, t]) => f <= n.from && n.to <= t)) unstyled.add(n.name)
  }})
  same("leaf nodes without a colour", [...unstyled], [])
}

finish("highlight")
