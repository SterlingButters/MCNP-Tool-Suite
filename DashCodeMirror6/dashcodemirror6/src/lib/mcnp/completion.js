// CodeMirror 6 completion source built on suggest.js.
import {snippetCompletion} from "@codemirror/autocomplete"
import {analyse} from "./analysis.js"
import {suggest} from "./suggest.js"

function toCompletion(o) {
  const c = {label: o.label, type: o.type}
  if (o.detail) c.detail = o.detail
  if (o.info) c.info = o.info
  if (o.boost) c.boost = o.boost
  if (o.template) return snippetCompletion(o.template, c) // ${1:field} tab stops
  if (o.apply) c.apply = o.apply
  return c
}

/**
 * Completion source for MCNP decks: card names and snippets in the data block,
 * keywords and enumerated values per card, particle designators, surface
 * types and macrobodies, cell keywords.
 *
 * @param {import("@codemirror/autocomplete").CompletionContext} context
 */
export function mcnpCompletionSource(context) {
  let r
  try {
    const {text, scan} = analyse(context.state.doc)
    r = suggest(text, context.pos, {explicit: context.explicit}, scan)
  } catch (e) {
    return null // unknown syntax means no suggestions, never an error
  }
  if (!r) return null
  return {
    from: r.from,
    options: r.options.map(toCompletion),
    // keep the list while the user types more of the same word; re-query at ',', '=', spaces ...
    validFor: /^[A-Za-z0-9_/]*$/,
  }
}
