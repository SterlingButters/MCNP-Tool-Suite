// Diagnostics as a CodeMirror linter, built on diagnose.js.
import {linter, lintGutter} from "@codemirror/lint"
import {ensureSyntaxTree, syntaxTree} from "@codemirror/language"
import {analyse} from "./analysis.js"
import {diagnose} from "./diagnose.js"

/**
 * Lines the grammar could not make sense of (`Stray` nodes) as "info"
 * diagnostics. They never block anything: the text stays in the deck, it is
 * just not highlighted as a known card.
 *
 * `c------ text` gets its own message: MCNP only reads a comment card when the
 * c (in columns 1-5) is followed by a blank (manual 4.4.3).
 */
export function strayDiagnostics(state) {
  const out = []
  const tree = ensureSyntaxTree(state, state.doc.length, 100) || syntaxTree(state)
  tree.iterate({
    enter(node) {
      if (node.name === "Stray") {
        const word = state.sliceDoc(node.from, Math.min(node.to, node.from + 24)).split(/\s/)[0]
        const message = /^[cC][^\w\s$]/.test(word)
          ? `"${word}" is not a comment card: MCNP needs a blank after the c ("c ${word.slice(1)}...").`
          : `Unrecognized syntax${word ? ` "${word}"` : ""}: the highlighter and checks skip this card.`
        out.push({from: node.from, to: Math.max(node.to, node.from + 1), severity: "info", message})
        return false
      }
    },
  })
  return out
}

/**
 * Options: those of diagnose() plus `gutter` (marker gutter), `delay` (ms),
 * `strays` (report unrecognized syntax as info, default true), and
 * `onDiagnostics(list)`, called after every run with [{line, column, severity, message}].
 *
 * Checking never throws: if the checker itself fails on some odd input, the
 * deck simply gets no diagnostics for that run.
 *
 * @param {object} [options]
 */
export function mcnpLinter({gutter = true, delay = 500, strays = true, onDiagnostics, ...options} = {}) {
  const source = view => {
    let found = []
    try {
      const {text, scan} = analyse(view.state.doc)
      found = diagnose(text, scan, options)
    } catch (e) {
      found = []
    }
    if (strays) {
      try { found = found.concat(strayDiagnostics(view.state)) } catch (e) { /* ignore */ }
    }
    if (onDiagnostics) {
      try {
        onDiagnostics(found.map(d => {
          const line = view.state.doc.lineAt(d.from)
          return {line: line.number, column: d.from - line.from + 1, severity: d.severity, message: d.message}
        }))
      } catch (e) { /* a failing listener must not break the editor */ }
    }
    return found
  }
  return gutter ? [linter(source, {delay}), lintGutter()] : linter(source, {delay})
}
