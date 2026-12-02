// New-line indentation: a card continues on lines indented 5+ columns.
import {indentService} from "@codemirror/language"
import {indentOf, isBlank, isCommentCard, endsWithAmp} from "./scan.js"

/** Indentation for the line at `pos`, from the line before it. Pure; exported for tests. */
export function indentFor(prevText) {
  if (isBlank(prevText) || isCommentCard(prevText)) return 0
  const ind = indentOf(prevText)
  if (ind >= 5) return ind              // inside a continuation: keep going
  return endsWithAmp(prevText) ? 8 : 0  // '&' asks for a continuation; otherwise a new card
}

export const mcnpIndent = indentService.of((context, pos) => {
  const cur = context.lineAt(pos, 1)
  if (cur.from === 0) return 0
  const prev = context.state.doc.lineAt(cur.from - 1)
  return indentFor(prev.text.slice(0, cur.from - prev.from))
})
