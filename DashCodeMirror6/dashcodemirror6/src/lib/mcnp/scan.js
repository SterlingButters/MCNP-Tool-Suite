// Dependency-free scanner for MCNP input decks.
//
// An MCNP deck is: optional `message:` block, a one-line title, then cell,
// surface and data blocks separated by blank lines. A card starts on a line
// indented fewer than 5 columns; it continues on lines indented 5+ columns
// or after a trailing `&`. `c` in columns 1-5 followed by a blank is a comment
// card, `$` starts an inline comment.
//
// The same layout rules live in tokens.js (for the Lezer parser). This module
// exists so completions, hovers and other editor features can ask "where am I
// in the deck?" without needing the parse tree.

export const BLOCKS = ["cell", "surface", "data"]

export const isBlank = s => /^[ \t\r]*$/.test(s)
export const isCommentCard = s => /^ {0,4}[cC](?:[ \t]|$)/.test(s)
export const stripInline = s => s.replace(/\$.*$/, "")
export const endsWithAmp = s => /&[ \t\r]*$/.test(stripInline(s))

/** Columns of leading whitespace; a tab advances to the next multiple of 8. */
export function indentOf(s) {
  let col = 0
  for (const ch of s) {
    if (ch === " ") col++
    else if (ch === "\t") col = (col & ~7) + 8
    else break
  }
  return col
}

/**
 * Width of a line in columns. MCNP expands tabs to the next multiple of 8
 * before it applies the 128-column limit (manual 4.4.1), so a tab can count as 8.
 */
export function columnsOf(s) {
  let col = 0
  for (let i = 0; i < s.length; i++) col = s.charCodeAt(i) === 9 ? (col & ~7) + 8 : col + 1
  return col
}

/** Index of the first character of `s` that ends beyond column `max` (s.length if none does). */
export function indexPastColumn(s, max) {
  let col = 0
  for (let i = 0; i < s.length; i++) {
    col = s.charCodeAt(i) === 9 ? (col & ~7) + 8 : col + 1
    if (col > max) return i
  }
  return s.length
}

export function splitLines(text) {
  const lines = []
  let from = 0
  for (;;) {
    const nl = text.indexOf("\n", from)
    const end = nl < 0 ? text.length : nl
    lines.push({from, to: end, text: text.slice(from, end).replace(/\r$/, "")})
    if (nl < 0) break
    from = nl + 1
  }
  return lines
}

/**
 * @returns {{lines, titleLine:number, messageEnd:number, cards:Array, blockOfLine:string[], cardOfLine:Array}}
 *   cards: {block, startLine, endLine}; blockOfLine[i] is
 *   "message" | "title" | "cell" | "surface" | "data" | "post".
 */
export function scanDeck(text) {
  const lines = splitLines(text)
  const n = lines.length
  const blockOfLine = new Array(n).fill("post")
  const cardOfLine = new Array(n).fill(null)
  const cards = []

  let i = 0, messageEnd = -1
  if (/^message:/i.test(lines[0].text)) {
    while (i < n && !isBlank(lines[i].text)) blockOfLine[i++] = "message"
    messageEnd = i - 1
    while (i < n && isBlank(lines[i].text)) blockOfLine[i++] = "message"
  }
  const titleLine = i
  if (i < n) blockOfLine[i++] = "title"
  // A restart ("continue-run") deck has CONTINUE as its title and goes straight to data cards.
  const isContinue = titleLine < n && /^\s*continue(?![A-Za-z0-9_])/i.test(lines[titleLine].text)

  // A blank line only ends a block once more content follows it, so an empty
  // line at the end of a block (where the next card gets typed) still belongs
  // to that block.
  let b = isContinue ? BLOCKS.length - 1 : 0, current = null, cont = false, pending = false, sawContent = false
  for (; i < n; i++) {
    const t = lines[i].text
    if (isBlank(t)) {
      // a blank line that follows the separator is where the next block starts
      blockOfLine[i] = pending ? (b + 1 < BLOCKS.length ? BLOCKS[b + 1] : "post") : BLOCKS[b]
      if (sawContent) pending = true
      continue
    }
    if (pending) { b++; pending = false; sawContent = false; current = null; cont = false }
    if (b >= BLOCKS.length) { for (let j = i; j < n; j++) blockOfLine[j] = "post"; break }
    sawContent = true
    blockOfLine[i] = BLOCKS[b]
    if (isCommentCard(t)) continue
    if (current && (cont || indentOf(t) >= 5)) {
      current.endLine = i
      cardOfLine[i] = current
    } else {
      current = {block: BLOCKS[b], startLine: i, endLine: i}
      cards.push(current)
      cardOfLine[i] = current
    }
    cont = endsWithAmp(t)
  }
  return {lines, titleLine, messageEnd, cards, blockOfLine, cardOfLine}
}

export function lineIndexAt(lines, pos) {
  let lo = 0, hi = lines.length - 1
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1
    if (lines[mid].from <= pos) lo = mid
    else hi = mid - 1
  }
  return lo
}

/** Text of a card from its first line up to `pos`, comments removed, '&' dropped. */
export function cardTextUpTo(scan, card, pos) {
  const {lines} = scan
  const last = lineIndexAt(lines, pos)
  const parts = []
  for (let i = card.startLine; i <= Math.min(card.endLine, last); i++) {
    if (isCommentCard(lines[i].text)) continue
    let t = i === last ? lines[i].text.slice(0, pos - lines[i].from) : lines[i].text
    t = stripInline(t).replace(/&[ \t]*$/, "")
    parts.push(t)
  }
  return parts.join(" ")
}

/** Full text of a card, comments removed. */
export function cardText(scan, card) {
  return cardTextUpTo(scan, card, scan.lines[card.endLine].to)
}
