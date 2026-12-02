// "What is being typed at this position?" for completions and hovers.
// Pure functions of (text, pos); no CodeMirror imports, so they run under Node.

import {scanDeck, lineIndexAt, cardTextUpTo, isCommentCard, indentOf, isBlank} from "./scan.js"

/** `*f4`, `+f6`, `phys`, `fmesh14` -> lower-case mnemonic letters ("f", "phys", "fmesh"). */
export function cardIdOf(token) {
  const m = /^[*+]?([A-Za-z]+)/.exec(token || "")
  return m ? m[1].toLowerCase() : null
}

/**
 * @returns {{
 *   kind: "none"|"cardName"|"particle"|"key"|"value"|"surfaceType"|"cellKey"|"cellFirst",
 *   block: string, cardId: string|null, key?: string, partial: string, from: number,
 *   tokens: string[], card: object|null, text: string
 * }}
 */
export function contextAt(text, pos, scan = scanDeck(text)) {
  const {lines} = scan
  const li = lineIndexAt(lines, pos)
  const line = lines[li]
  const col = pos - line.from
  const prefix = line.text.slice(0, col)
  const block = scan.blockOfLine[li]
  const none = {kind: "none", block, cardId: null, partial: "", from: pos, tokens: [], card: null, text: ""}

  if (block === "title" || block === "message" || block === "post") return none
  if (isCommentCard(line.text) || prefix.includes("$")) return {...none, inComment: true}

  // A whitespace-only line indented 5+ columns continues the previous card.
  let card = scan.cardOfLine[li]
  if (!card && isBlank(line.text) && indentOf(line.text) >= 5 && li > 0) card = scan.cardOfLine[li - 1]
  const cardText = card ? cardTextUpTo(scan, card, pos) : prefix
  const base = {block, card, text: cardText, tokens: [], cardId: null, partial: "", from: pos}

  // particle list:  imp:n,p   phys:   f4:n,
  let m = /(?:^|[\s,=(])([A-Za-z][A-Za-z0-9]*):([A-Za-z,]*)$/.exec(cardText)
  if (m && block !== "surface") {
    const first = /^\s*(\S+)/.exec(cardText)
    return {...base, kind: "particle", cardId: cardIdOf(first && first[1]), key: m[1].toLowerCase(),
            partial: m[2], from: pos - m[2].length, tokens: cardText.trim().split(/\s+/)}
  }

  // value after `=`:  geom=xy|    out = |
  m = /([A-Za-z_][A-Za-z0-9_]*)(?::[A-Za-z,]*)?\s*=\s*([A-Za-z0-9_.\-]*)$/.exec(cardText)
  if (m) {
    const first = /^\s*(\S+)/.exec(cardText)
    return {...base, kind: "value", cardId: block === "data" ? cardIdOf(first && first[1]) : null,
            key: m[1].toLowerCase(), partial: m[2], from: pos - m[2].length, tokens: cardText.trim().split(/\s+/)}
  }

  // ordinary token start
  const partial = /[A-Za-z0-9_\/]*$/.exec(cardText)[0]
  const done = cardText.slice(0, cardText.length - partial.length)
  const tokens = done.match(/\S+/g) || []
  const out = {...base, partial, from: pos - partial.length, tokens, cardId: cardIdOf(tokens[0])}

  if (block === "data") {
    if (!tokens.length) return {...out, kind: "cardName"}
    return {...out, kind: "key"}
  }
  if (block === "cell") {
    if (tokens.length === 1) return {...out, kind: "cellFirst"}
    if (tokens.length >= 3) return {...out, kind: "cellKey"}
    return {...out, kind: "none"}
  }
  if (block === "surface") {
    const numeric = t => /^[-+*]?\d+$/.test(t)
    if (tokens.length === 1 || (tokens.length === 2 && numeric(tokens[1]))) return {...out, kind: "surfaceType"}
    return {...out, kind: "none"}
  }
  return {...out, kind: "none"}
}
