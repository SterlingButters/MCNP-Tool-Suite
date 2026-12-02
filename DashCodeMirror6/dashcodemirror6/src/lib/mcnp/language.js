import {parser} from "./parser.js"
import {LRLanguage, LanguageSupport} from "@codemirror/language"
import {mcnpFolding, mcnpFoldProps} from "./fold.js"
import {mcnpDelimiters} from "./delimiters.js"
import {mcnpHighlighting} from "./highlight.js"
import {mcnpCompletionSource} from "./completion.js"
import {mcnpHover} from "./hover.js"
import {mcnpLinter} from "./lint.js"
import {mcnpIndent} from "./indent.js"
import {baseTheme} from "./theme.js"

export const mcnpLanguage = LRLanguage.define({
  name: "mcnp",
  parser: parser.configure({
    props: [
      mcnpHighlighting,
      mcnpFoldProps,
    ],
  }),
  languageData: {
    commentTokens: {line: "$"},
    closeBrackets: {brackets: ["("]},
  },
})

/**
 * CodeMirror 6 support for MCNP input decks: parser, highlighting, folding (cards,
 * distributions, responses, tallies, blocks, comment runs: fold.js), the block
 * delimiters (delimiters.js), and (each optional) completion, hover docs, diagnostics,
 * new-line indentation.
 *
 * @param {{completion?: boolean, hover?: boolean, lint?: boolean | object, indent?: boolean}} [config]
 */
export function mcnp(config = {}) {
  const {completion = true, hover = true, lint = true, indent = true} = config
  const ext = [baseTheme, mcnpDelimiters, mcnpFolding]
  if (completion) ext.push(mcnpLanguage.data.of({autocomplete: mcnpCompletionSource}))
  if (hover) ext.push(mcnpHover(typeof hover === "object" ? hover : undefined))
  if (lint) ext.push(mcnpLinter(typeof lint === "object" ? lint : undefined))
  if (indent) ext.push(mcnpIndent)
  return new LanguageSupport(mcnpLanguage, ext)
}
