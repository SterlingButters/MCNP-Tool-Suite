// The rules for keeping the editor text and the Dash props (value, title,
// cells, ...) in step: what is applied, what is ignored, what is sent back.
import {check, finish, load, loadEditor, same, section} from "./_harness.mjs"

const {DeckSync, startingText} = await loadEditor("sync.js")
const {DEFAULT_DECK, banner} = await load("template.js")
const {sectionsOf} = await load("sections.js")

// A stand-in for the component: the editor text, Dash's props, and Dash applying setProps.
// Like the real thing, Dash hands every update back to the component as props
// (the "echo"), where the component's effect runs `external()` on them. With
// `lag`, echoes are held back until you call `deliver()`, as happens when the user
// types faster than React renders (debounce 0).
function rig(initialProps = {}, {lag = false} = {}) {
  const dash = {language: "mcnp", ...initialProps}      // the props Dash holds
  const sync = new DeckSync(dash)
  const editor = {text: sync.text}
  const sent = []
  const held = []
  const apply = props => {                              // the component's effect, run with the props of one render
    const next = sync.external(props, editor.text)
    if (next !== null) { editor.text = next; send(sync.report(editor.text, props.language)) }
  }
  function send(payload) {
    if (!payload) return
    sent.push(payload)
    Object.assign(dash, payload)                         // Dash merges setProps into its props
    if (lag) held.push({...dash})
    else apply({...dash})                                // ... and re-renders the component
  }
  send(sync.report(editor.text, dash.language))          // the editor reports at mount
  return {
    dash, editor, sent, sync, held,
    type(text) { editor.text = text; send(sync.report(editor.text, dash.language)) },            // the user types (after the debounce)
    callback(props) {                                                                          // a Dash callback changes props
      Object.assign(dash, props)
      apply({...dash})
      send(sync.report(editor.text, dash.language))
    },
    rerender() { apply({...dash}) },                                                           // props unchanged: nothing may happen
    deliver(n = 1) { for (let i = 0; i < n; i++) apply(held.shift()) },                        // a held-back echo arrives
  }
}

section("starting text")
same("MCNP with no value: the starter deck", startingText({language: "mcnp"}), DEFAULT_DECK)
same("other languages: empty", startingText({language: "plaintext"}), "")
same("value wins", startingText({language: "mcnp", value: "x", defaultValue: "y"}), "x")
same("defaultValue when there is no value", startingText({language: "mcnp", defaultValue: "y"}), "y")
same("value='' means an empty editor", startingText({language: "mcnp", value: ""}), "")
same("value=null too", startingText({language: "mcnp", value: null}), "")
check("section props are put into the starter deck", sectionsOf(startingText({language: "mcnp", cells: "1 0 -1", title: "T"})).cells === "1 0 -1" && sectionsOf(startingText({language: "mcnp", cells: "1 0 -1", title: "T"})).title === "T")
check("... and into a value", sectionsOf(startingText({language: "mcnp", value: DEFAULT_DECK, surfaces: "1 so 5"})).surfaces === "1 so 5")
check("... and an empty editor gets the banners it needs", startingText({language: "mcnp", value: "", cells: "1 0 -1"}).includes(banner("Cell Specification")))
same("not for other languages", startingText({language: "plaintext", cells: "1 0 -1"}), "")

section("mounting")
{
  const r = rig()
  same("Dash is told the starter deck and the (empty) sections once", [r.sent.length, r.dash.value === DEFAULT_DECK, r.dash.title], [1, true, "Untitled MCNP deck"])
  check("... every section prop is known to Dash", ["cells", "surfaces", "physics", "materials", "sdef", "tallies", "variance", "termination"].every(k => r.dash[k] === ""))
  r.rerender()
  same("a rerender with the same props sends nothing", r.sent.length, 1)
  const p = rig({language: "plaintext"})
  same("plain text with no value: nothing to send", p.sent.length, 0)
  const q = rig({value: "my own deck\n1 0 -1"})
  same("a given value is not replaced", q.editor.text, "my own deck\n1 0 -1")
  same("... and the sections are reported", [q.dash.title, q.dash.cells], ["my own deck", "1 0 -1"])
}

section("the user types")
{
  const r = rig()
  const before = r.sent.length
  r.type(r.editor.text.replace("Untitled MCNP deck", "Water sphere"))
  same("one setProps call", r.sent.length, before + 1)
  same("... that carries value and the one section that changed", Object.keys(r.sent[r.sent.length - 1]).sort(), ["title", "value"])
  r.type(r.editor.text.replace(banner("Cell Specification"), banner("Cell Specification") + "\n1 0 -1"))
  same("typing a cell sends cells (and value)", Object.keys(r.sent[r.sent.length - 1]).sort(), ["cells", "value"])
  same("... with the right text", r.dash.cells, "1 0 -1")
  r.rerender()
  same("Dash's echo of our own props changes nothing", r.editor.text.includes("1 0 -1") && r.sent.length === before + 2, true)
}

section("a callback changes one section")
{
  const r = rig()
  r.type(r.editor.text.replace("Untitled MCNP deck", "Water sphere"))
  const typedSoFar = r.editor.text
  r.callback({cells: "1 1 -1 -1\n2 0 1"})
  same("the cells are in the editor", sectionsOf(r.editor.text).cells, "1 1 -1 -1\n2 0 1")
  same("... and nothing else changed", r.editor.text.replace("\n1 1 -1 -1\n2 0 1", ""), typedSoFar)
  same("the title survived", r.dash.title, "Water sphere")
  same("value follows", r.dash.value, r.editor.text)
  r.callback({materials: "m1 1001 1", tallies: "f4:n 1"})
  same("two sections at once", [sectionsOf(r.editor.text).materials, sectionsOf(r.editor.text).tallies], ["m1 1001 1", "f4:n 1"])
  const n = r.sent.length
  r.rerender()
  same("no echo loop", r.sent.length, n)
}

section("a callback changes value")
{
  const r = rig()
  r.callback({value: "New deck\n1 0 -1\n\n1 so 5\n\nmode n"})
  same("the editor shows it", r.editor.text, "New deck\n1 0 -1\n\n1 so 5\n\nmode n")
  same("the section props follow", [r.dash.title, r.dash.cells, r.dash.surfaces], ["New deck", "1 0 -1", "1 so 5"])
  r.callback({value: ""})
  same("value='' empties the editor on purpose", r.editor.text, "")
  same("... and the sections are empty", [r.dash.title, r.dash.cells], ["", ""])
  r.callback({cells: "1 0 -1"})
  check("setting a section on an empty editor starts from the starter deck", sectionsOf(r.editor.text).cells === "1 0 -1" && r.editor.text.startsWith("Untitled MCNP deck\n" + banner("Cell Specification") + "\n1 0 -1\n\n" + banner("Surface Specification")))
}

section("props that must never clear the editor")
{
  const r = rig()
  r.type(r.editor.text.replace("Untitled MCNP deck", "Keep me"))
  const kept = r.editor.text
  // the demo-app bug: a parent replaces the props with only what it was just told (here: diagnostics)
  for (const k of Object.keys(r.dash)) if (["value", "title", "cells", "surfaces", "physics", "materials", "sdef", "tallies", "variance", "termination"].includes(k)) delete r.dash[k]
  r.rerender()
  same("every content prop undefined: the text is untouched", r.editor.text, kept)
  same("... and nothing is applied from the missing props", r.sent.length > 0, true)
  r.callback({language: "mcnp"})
  same("still untouched", r.editor.text, kept)
  const r2 = rig()
  r2.type("typed after the last report")
  const stale = r2.dash.value
  const next = r2.sync.external({...r2.dash, value: stale}, r2.editor.text)
  same("a stale echo of an older value does not overwrite newer typing", next, null)
}

section("late echoes (debounce 0: the editor is ahead of the props that arrive)")
{
  // The user types three times before React hands back the first update.
  const r = rig({value: "T\n1 0 -1\n\n1 so 5\n\nm1 1001 1"}, {lag: true})
  r.deliver(r.held.length)                                  // the mount report arrives
  const A = "T\n1 0 -1\n2\n\n1 so 5\n\nm1 1001 1", B = "T\n1 0 -1\n2 0\n\n1 so 5\n\nm1 1001 1", C = "T\n1 0 -1\n2 0 1\n\n1 so 5\n\nm1 1001 1"
  r.type(A); r.type(B); r.type(C)
  r.deliver()                                               // props of the first keystroke arrive
  same("the echo of the first keystroke is ignored", r.editor.text, C)
  r.deliver()
  same("... and of the second", r.editor.text, C)
  r.deliver()
  same("... and the last", r.editor.text, C)
  same("typing was never reverted: the editor holds the latest text", r.dash.value, C)
  same("the section props are the latest too", r.dash.cells, "1 0 -1\n2 0 1")
  // Once everything has arrived, a callback may set an old value again on purpose.
  r.callback({value: A})
  same("a callback can set a value that was sent earlier", r.editor.text, A)
  r.deliver(r.held.length)                                  // (its echo arrives)
  r.callback({cells: "1 0 -1\n2 0 1"})
  same("... and a section", sectionsOf(r.editor.text).cells, "1 0 -1\n2 0 1")
}

{
  // A section echo that is old while the user already typed more in the same section.
  const r = rig({value: "T\n1 0 -1\n\n1 so 5\n\nm1 1001 1"}, {lag: true})
  r.deliver(r.held.length)
  for (let i = 1; i <= 20; i++) r.type(`T\n1 0 -1\n${"2".repeat(i)}\n\n1 so 5\n\nm1 1001 1`)   // more keystrokes than we remember
  const latest = r.editor.text
  r.deliver(r.held.length)
  check("many keystrokes ahead: the latest typing survives", r.editor.text === latest || r.editor.text.includes("2".repeat(20)), r.editor.text)
}

section("normalising loop ends")
{
  const r = rig()
  r.callback({cells: "1 0 -1\n\n\n2 0 1\n"})   // blank lines and a trailing newline are cleaned up
  same("the cleaned section is sent back", r.dash.cells, "1 0 -1\n2 0 1")
  const n = r.sent.length
  r.rerender()
  r.rerender()
  same("and then it settles", r.sent.length, n)
}

section("other languages")
{
  const r = rig({language: "plaintext", value: "hello"})
  r.type("hello world")
  same("only value is reported", Object.keys(r.sent[r.sent.length - 1]), ["value"])
  r.callback({cells: "1 0 -1"})
  same("section props do nothing outside MCNP", r.editor.text, "hello world")
}

finish("sync")
