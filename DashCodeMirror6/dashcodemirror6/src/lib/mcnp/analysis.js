// One scan of the document, shared by completion, hover and lint.
import {scanDeck} from "./scan.js"

const cache = new WeakMap()

/** @param {import("@codemirror/state").Text} doc  @returns {{text: string, scan: ReturnType<typeof scanDeck>}} */
export function analyse(doc) {
  let a = cache.get(doc) // CodeMirror documents are immutable: one entry per document version
  if (!a) {
    const text = doc.toString()
    a = {text, scan: scanDeck(text)}
    cache.set(doc, a)
  }
  return a
}
