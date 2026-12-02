// CodeMirror 6 editor assembly for the Dash component: everything that does
// not depend on React.
import {Annotation, Compartment, EditorState} from "@codemirror/state"
import {
  EditorView, keymap, lineNumbers, highlightActiveLine, highlightActiveLineGutter,
  drawSelection, dropCursor, highlightSpecialChars, rectangularSelection, crosshairCursor,
} from "@codemirror/view"
import {defaultKeymap, history, historyKeymap, indentWithTab} from "@codemirror/commands"
import {bracketMatching, codeFolding, foldGutter, foldKeymap, indentUnit} from "@codemirror/language"
import {autocompletion, closeBrackets, closeBracketsKeymap, completionKeymap} from "@codemirror/autocomplete"
import {highlightSelectionMatches, searchKeymap} from "@codemirror/search"
import {lintKeymap} from "@codemirror/lint"
import {mcnp, mcnpDark, mcnpLight} from "../mcnp/index.js"
import {columnLimit} from "./columns.js"

/** Marks transactions that apply a `value` coming from Dash, so they are not echoed back. */
export const External = Annotation.define()

/** The compartments that can be reconfigured while the editor lives. */
export function makeCompartments() {
  return {
    theme: new Compartment(), language: new Compartment(), readOnly: new Compartment(),
    lineNumbers: new Compartment(), foldGutter: new Compartment(), wrapping: new Compartment(),
    tabSize: new Compartment(),
  }
}

export const isDark = theme => !/light/i.test(theme || "") // "one-dark" | "dark" | anything else dark; "one-light" | "light" -> light

export const themeExtension = theme => (isDark(theme) ? mcnpDark : mcnpLight)

/** Folded text shows how much it hides: "⋯ 12 lines" (click to unfold). */
// spacing only: the MCNP themes (theme.js) colour the placeholder like the gutter
const foldPlaceholderTheme = EditorView.baseTheme({
  ".cm-foldPlaceholder": {marginLeft: "8px", cursor: "pointer", fontSize: "0.85em"},
})

export const foldPlaceholder = [foldPlaceholderTheme, codeFolding({
  preparePlaceholder: (state, range) =>
    state.doc.lineAt(range.to).number - state.doc.lineAt(range.from).number,
  placeholderDOM(view, onclick, hidden) {
    const el = document.createElement("span")
    el.className = "cm-foldPlaceholder"
    el.textContent = `⋯ ${hidden} line${hidden === 1 ? "" : "s"}`
    el.title = "Unfold"
    el.setAttribute("aria-label", `folded: ${hidden} lines, click to unfold`)
    el.onclick = onclick
    return el
  },
})]

/** Language support for the `language` prop; anything but "mcnp" is plain text. */
export function languageExtension(language, {completion, hover, lint, onDiagnostics, maxColumns, enforceColumns, ruler}) {
  if (language !== "mcnp") return []
  const lintOptions = lint ? {onDiagnostics, maxColumns: maxColumns > 0 ? maxColumns : null} : false
  // The completion machinery itself (autocompletion()) is static, see createExtensions:
  // removing it while a debounced update is pending breaks the editor. Here we only
  // decide whether the MCNP completion source is offered.
  return [
    mcnp({completion, hover, lint: lintOptions}),
    columnLimit({max: maxColumns, enforce: enforceColumns, ruler}),
  ]
}

export const lineNumbersExtension = on => (on ? [lineNumbers(), highlightActiveLineGutter()] : [])
export const foldGutterExtension = on => (on ? foldGutter() : [])
export const wrappingExtension = on => (on ? EditorView.lineWrapping : [])
export const readOnlyExtension = on => EditorState.readOnly.of(!!on)
export const tabSizeExtension = n => EditorState.tabSize.of(n > 0 ? n : 4)

/**
 * All static extensions plus the compartments (initial contents filled in by
 * the caller through `initial`).
 */
export function createExtensions(c, initial) {
  return [
    c.lineNumbers.of(initial.lineNumbers),
    foldPlaceholder,
    c.foldGutter.of(initial.foldGutter),
    highlightSpecialChars(),
    history(),
    drawSelection(),
    dropCursor(),
    EditorState.allowMultipleSelections.of(true),
    // MCNP continuation lines need 5+ columns of indent, so one indent step is 8 spaces.
    indentUnit.of("        "),
    bracketMatching(),
    closeBrackets(),
    autocompletion({icons: true, maxRenderedOptions: 200}),
    rectangularSelection(),
    crosshairCursor(),
    highlightActiveLine(),
    highlightSelectionMatches(),
    keymap.of([
      ...closeBracketsKeymap, ...defaultKeymap, ...searchKeymap, ...historyKeymap,
      ...foldKeymap, ...completionKeymap, ...lintKeymap, indentWithTab,
    ]),
    EditorView.theme({
      "&": {height: "100%"},
      ".cm-scroller": {overflow: "auto", fontFamily: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"},
    }),
    c.theme.of(initial.theme),
    c.language.of(initial.language),
    c.readOnly.of(initial.readOnly),
    c.wrapping.of(initial.wrapping),
    c.tabSize.of(initial.tabSize),
  ]
}

/** Smallest single change turning `a` into `b` (common prefix and suffix removed). */
export function diffRange(a, b) {
  const max = Math.min(a.length, b.length)
  let start = 0
  while (start < max && a.charCodeAt(start) === b.charCodeAt(start)) start++
  let endA = a.length, endB = b.length
  while (endA > start && endB > start && a.charCodeAt(endA - 1) === b.charCodeAt(endB - 1)) { endA--; endB-- }
  return {from: start, to: endA, insert: b.slice(start, endB)}
}
