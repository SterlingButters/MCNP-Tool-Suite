// The line-width limit as an editor feature: a ruler after the last allowed
// column, and (optionally) no typing past it. The same limit is reported by
// the checker (diagnose.js), so lines that arrive some other way, such as a
// paste, are still flagged.
import {EditorState} from "@codemirror/state"
import {EditorView} from "@codemirror/view"
import {columnsOf} from "../mcnp/scan.js"

const LINE = "rgba(128, 128, 128, 0.4)"

/** A thin vertical line right after column `max` (the text starts 6px in, see .cm-line). */
const ruler = max => EditorView.theme({
  ".cm-content": {
    backgroundImage: `linear-gradient(to right, transparent calc(${max}ch + 6px), ${LINE} calc(${max}ch + 6px), ${LINE} calc(${max}ch + 7px), transparent calc(${max}ch + 7px))`,
    backgroundRepeat: "no-repeat",
  },
})

/**
 * Refuse typed characters that would push a line past `max` columns. Only
 * typing is checked: deleting, pressing Enter, pasting, completions and
 * changes from your own code always go through (what they leave behind is
 * reported by the checker), so a line that is already too long can always be fixed.
 */
const limitTyping = max => EditorState.transactionFilter.of(tr => {
  if (!tr.docChanged || !tr.isUserEvent("input.type")) return tr
  if (tr.newDoc.length <= tr.startState.doc.length) return tr // never refuse a deletion
  let splits = false, tooLong = false
  tr.changes.iterChanges((fromA, toA, fromB, toB, inserted) => { if (inserted.lines > 1) splits = true })
  if (splits) return tr // a line break only makes lines shorter
  tr.changes.iterChangedRanges((fromA, toA, fromB, toB) => {
    const doc = tr.newDoc
    for (let n = doc.lineAt(fromB).number, last = doc.lineAt(toB).number; n <= last && !tooLong; n++) {
      if (columnsOf(doc.line(n).text) > max) tooLong = true
    }
  })
  return tooLong ? [] : tr
})

/**
 * @param {{max: number, enforce?: boolean, ruler?: boolean}} options  `max` <= 0 turns everything off
 */
export function columnLimit({max, enforce = true, ruler: showRuler = true}) {
  if (!(max > 0)) return []
  return [showRuler ? ruler(max) : [], enforce ? limitTyping(max) : []]
}
