// External tokenizers for mcnp.grammar.
//
// MCNP is a column/line-oriented format, which an LR grammar can't see by
// itself. These tokenizers turn the layout rules (manual 4.4) into tokens:
//
//   * a newline followed by a line indented 5+ columns continues the card
//   * a newline after a line that ends in '&' continues the card
//   * a newline followed by a comment card ("c" in columns 1-5) is skipped
//   * a newline followed by a blank line ends a block
//   * any other newline starts a new card
//
// All of that is decided in `lines`. The other tokenizers recognise the
// message block / title / trailing text, comments, free-text cards (FC, SC),
// card names (one token per category), surface types and ordinary words.
// Words are classified by what the parser can accept at that point
// (`stack.canShift`), which is how `-3` becomes a surface sense plus a surface
// id inside a cell's geometry but stays one number everywhere else, and how
// the digits of `m1`, `f4`, `si3` or `tr2` become an id of the right kind.
//
// The same layout rules are implemented, for editor features that don't need
// the parse tree, in scan.js.

import {ExternalTokenizer} from "@lezer/lr"
import {
  Message, Title, ContinueTitle, Post, newCard, blockBreak, tailBreak, lineSkip, Comment, FreeText,
  GeometryCard, TransformCard, MaterialCard, CompositionCard, PhysicsCard, SourceCard, TallyCard,
  PerturbCard, MeshCard, VarianceCard, ControlCard, MiscCard, UnknownCard, LabelCard, VerticalMark, ReadName,
  SurfaceType, MacrobodyType, UnknownSurface,
  CellKey, ParamName, Name, LibraryId, Shorthand, VoidMaterial, Like, But,
  EnumValue, ParticleName, ParticleList, SenseNeg, SensePos, UnionOp, ComplementOp,
  DistRef, FilePath, CardId, MaterialId, TallyId, DistId, TransformId, Placeholder,
} from "./parser.terms.js"
import {CARD_CATEGORY, SURFACE_TYPES, ENUM_WORDS, PARTICLE_SYMBOLS, CARD_FLAGS} from "./vocab.js"

const NL = 10, CR = 13, SP = 32, TAB = 9
const AMP = 38, DOLLAR = 36, PLUS = 43, COMMA = 44, MINUS = 45, DOT = 46, SLASH = 47
const COLON = 58, EQ = 61, HASH = 35, UNDERSCORE = 95
const UC = 67, LC = 99 // 'C' and 'c'

const isDigit = ch => ch >= 48 && ch <= 57
const isLetter = ch => (ch >= 65 && ch <= 90) || (ch >= 97 && ch <= 122)
const isWordChar = ch => isLetter(ch) || isDigit(ch) || ch === UNDERSCORE
const isHSpace = ch => ch === SP || ch === TAB || ch === CR
const isBlankOrEnd = ch => ch < 0 || ch === SP || ch === TAB || ch === NL || ch === CR

// ---- helpers over the input stream ------------------------------------------

/** Offset (<= 0) of the first character of the current line. */
function lineStart(input) {
  let k = 0
  for (;;) {
    const ch = input.peek(k - 1)
    if (ch < 0 || ch === NL) return k
    k--
  }
}

/** Is the line that starts at offset `s` empty or only blanks? */
function blankLineAt(input, s) {
  for (let k = s;; k++) {
    const ch = input.peek(k)
    if (ch < 0 || ch === NL) return true
    if (!isHSpace(ch)) return false
  }
}

/** Offset of the start of the line before the one starting at `s`; null at the start of the file. */
function prevLineStart(input, s) {
  if (input.peek(s - 1) < 0) return null
  let k = s - 1 // the newline that ends the previous line
  while (input.peek(k - 1) >= 0 && input.peek(k - 1) !== NL) k--
  return k
}

function lineTextAt(input, s) {
  let e = s
  while (input.peek(e) >= 0 && input.peek(e) !== NL) e++
  return input.read(input.pos + s, input.pos + e)
}

const MESSAGE_START = /^message:/i

/**
 * Does the block that ends at the current newline contain anything (cards or
 * comment cards)? The title line alone does not count: "Title", a blank line,
 * "1 0 -1" is a deck whose first block starts after the blank line (this is
 * how scan.js reads it too). A block that holds only comment cards does count,
 * which is what lets the starter deck's banner-only blocks end at their blank line.
 */
function blockHasContent(input) {
  let s = lineStart(input), count = 1
  for (;;) { // walk up to the first line of this run of non-blank lines
    const p = prevLineStart(input, s)
    if (p === null || blankLineAt(input, p)) break
    s = p
    count++
  }
  if (count > 1) return true
  const text = lineTextAt(input, s)
  if (input.pos + s === 0) return MESSAGE_START.test(text) // the first line: a message block, else the title
  // A single line after a message block is the title.
  let p = prevLineStart(input, s)
  while (p !== null && blankLineAt(input, p)) p = prevLineStart(input, p)
  if (p === null) return true
  for (;;) { // first line of the run before the blank lines
    const q = prevLineStart(input, p)
    if (q === null || blankLineAt(input, q)) break
    p = q
  }
  return !(input.pos + p === 0 && MESSAGE_START.test(lineTextAt(input, p)))
}

/** Is the line starting at offset `s` a comment card ('c' in columns 1-5, then blank)? */
function isCommentCardAt(input, s) {
  let k = s, cols = 0
  while (input.peek(k) === SP && cols < 5) { k++; cols++ }
  const ch = input.peek(k)
  return cols <= 4 && (ch === LC || ch === UC) && isBlankOrEnd(input.peek(k + 1))
}

/** Does the line that ends at the current newline end in '&' (ignoring a '$' comment)? */
function lineEndsWithAmp(input) {
  const s = lineStart(input)
  if (s === 0) return false
  if (input.pos + s === 0) return false // the title line is free text
  if (isCommentCardAt(input, s)) return false
  let end = 0
  for (let k = s; k < 0; k++) if (input.peek(k) === DOLLAR) { end = k; break }
  let k = end - 1
  while (k >= s && isHSpace(input.peek(k))) k--
  return k >= s && input.peek(k) === AMP
}

function toLineEnd(input) {
  while (input.next >= 0 && input.next !== NL) input.advance()
}

/** Only blanks (and fewer than five columns of them) between the start of the line and here? */
function inFirstFiveColumns(input) {
  const s = lineStart(input)
  if (-s >= 5) return false
  for (let k = s; k < 0; k++) if (input.peek(k) !== SP) return false
  return true
}

// ---- message block, title, trailing text ---------------------------------------

const MESSAGE = "message:"

/** `message:` block at the very start of the file, up to the first blank line. */
export const message = new ExternalTokenizer(input => {
  if (input.pos !== 0) return
  for (let i = 0; i < MESSAGE.length; i++) if ((input.peek(i) | 32) !== MESSAGE.charCodeAt(i)) return
  for (;;) {
    toLineEnd(input)
    if (input.next < 0) break
    // at a newline: stop if the next line is blank
    let o = 1
    while (isHSpace(input.peek(o))) o++
    if (input.peek(o) === NL || input.peek(o) < 0) break
    input.advance() // the newline
  }
  input.acceptToken(Message)
})

// A restart ("continue-run") deck has CONTINUE as the first entry of the title line (manual 4.3).
const CONTINUE_LINE = /^\s*continue(?![A-Za-z0-9_])/i

/**
 * The title: the first line (after a message block). It may be empty (manual
 * 4.4.2), in which case the token has no length.
 */
export const title = new ExternalTokenizer((input, stack) => {
  if (input.next < 0 || !stack.canShift(Title)) return
  let len = 0
  while (input.peek(len) >= 0 && input.peek(len) !== NL) len++
  const text = input.read(input.pos, input.pos + len)
  input.acceptToken(stack.canShift(ContinueTitle) && CONTINUE_LINE.test(text) ? ContinueTitle : Title, len)
}, {contextual: true})

/** Everything after the data block's terminating blank line is ignored by MCNP. */
export const tail = new ExternalTokenizer((input, stack) => {
  if (input.next < 0 || !stack.canShift(Post)) return
  while (input.next >= 0) input.advance()
  input.acceptToken(Post)
}, {contextual: true})

// ---- newlines ------------------------------------------------------------------

/**
 * Decide what the newline at the current position means by looking at the
 * line that follows (without consuming it). Contextual because it asks the
 * parser whether a new card or block may start here.
 */
export const lines = new ExternalTokenizer((input, stack) => {
  if (input.next !== NL) return

  // '&' was the last thing on the line: the next line belongs to this card.
  if (lineEndsWithAmp(input)) {
    input.acceptToken(lineSkip, 1)
    return
  }

  // Measure the indent of the next line.
  let off = 1, col = 0
  for (;; off++) {
    const ch = input.peek(off)
    if (ch === SP) col++
    else if (ch === TAB) col = (col & ~7) + 8
    else if (ch !== CR) break
  }
  const first = input.peek(off)

  if (first < 0) { // trailing newline at end of file
    input.acceptToken(lineSkip, 1)
    return
  }

  if (first === NL) { // blank line: swallow all consecutive ones
    let end = off + 1, atEof = false
    for (;;) {
      let o = end, ch = input.peek(o)
      while (isHSpace(ch)) ch = input.peek(++o)
      if (ch === NL) end = o + 1
      else { atEof = ch < 0; break }
    }
    const term = atEof || !blockHasContent(input) ? lineSkip
      : stack.canShift(blockBreak) ? blockBreak
      : stack.canShift(tailBreak) ? tailBreak
      : lineSkip
    input.acceptToken(term, end)
    return
  }

  if (col >= 5) { // continuation line
    input.acceptToken(lineSkip, 1)
    return
  }

  if ((first === LC || first === UC) && isBlankOrEnd(input.peek(off + 1))) { // comment card
    input.acceptToken(lineSkip, 1)
    return
  }

  // A new card, unless the parser is not at a spot where one can start (e.g.
  // comment lines directly after a block break): then it is plain whitespace.
  input.acceptToken(stack.canShift(newCard) ? newCard : lineSkip, 1)
}, {contextual: true})

// ---- comments -----------------------------------------------------------------

/** `$ ...` to end of line, and `c ...` comment cards in columns 1-5. */
export const comments = new ExternalTokenizer(input => {
  const ch = input.next
  if (ch === DOLLAR) {
    toLineEnd(input)
    input.acceptToken(Comment)
    return
  }
  if (ch !== LC && ch !== UC) return

  // Only spaces (at most four) may sit between the line start and the 'c'.
  let k = 1
  for (; k <= 5; k++) {
    const p = input.peek(-k)
    if (p < 0 || p === NL) break
    if (p !== SP) return
  }
  if (k > 5) return
  if (!isBlankOrEnd(input.peek(1))) return
  toLineEnd(input)
  input.acceptToken(Comment)
})

// ---- free text (FC / SC cards) --------------------------------------------------------

/** One line of free text after an FC/SC card name; stops at a '$' comment. */
export const freetext = new ExternalTokenizer((input, stack) => {
  const ch = input.next
  if (ch < 0 || ch === NL || ch === DOLLAR || isHSpace(ch) || !stack.canShift(FreeText)) return
  if (isLetter(input.peek(-1))) return // `fc4`: the 4 is the tally id, not text
  let len = 0, last = 0
  for (;;) {
    const c = input.peek(len)
    if (c < 0 || c === NL || c === DOLLAR) break
    len++
    if (!isHSpace(c)) last = len
  }
  input.acceptToken(FreeText, last)
}, {contextual: true})

// ---- card names ----------------------------------------------------------------------

const CARD_TERMS = {
  geometry: GeometryCard, material: MaterialCard, physics: PhysicsCard, source: SourceCard,
  tally: TallyCard, perturbation: PerturbCard, mesh: MeshCard, variance: VarianceCard,
  control: ControlCard, misc: MiscCard,
}
// Cards whose arguments are free text.
const LABEL_CARDS = new Set(["fc", "sc"])

/** Do only digits (up to a non-word character) follow the `n` letters at the stream position? */
function onlyDigitsFollow(input, n) {
  let i = n
  while (isDigit(input.peek(i))) i++
  return !isWordChar(input.peek(i))
}

/**
 * First word of a data card: the letters of `f4`, `fmesh14`, `m1`, `sdef`,
 * `imp`. The term returned depends on the card's category in the generated
 * catalog; the digits that may follow are a separate id token (see `words`).
 * Also the `#` that starts a vertical-format header (manual 4.4.5.2).
 */
export const cardnames = new ExternalTokenizer((input, stack) => {
  const ch = input.next
  if (ch === HASH) {
    if (stack.canShift(VerticalMark) && inFirstFiveColumns(input)) input.acceptToken(VerticalMark, 1)
    return
  }
  if (!isLetter(ch)) return
  if (stack.canShift(ReadName) && !stack.canShift(UnknownCard)) {      // READ in cells / surfaces
    let k = 0
    while (isLetter(input.peek(k))) k++
    if (k === 4 && input.read(input.pos, input.pos + 4).toLowerCase() === "read") input.acceptToken(ReadName, 4)
    return
  }
  if (!stack.canShift(UnknownCard)) return
  let n = 0
  while (isLetter(input.peek(n))) n++
  const letters = input.read(input.pos, input.pos + n).toLowerCase()
  let term = CARD_TERMS[CARD_CATEGORY[letters]] ?? UnknownCard
  if (letters === "m" && stack.canShift(CompositionCard)) term = CompositionCard
  else if (letters === "tr") term = TransformCard
  else if (LABEL_CARDS.has(letters) && stack.canShift(LabelCard) && onlyDigitsFollow(input, n)) term = LabelCard
  input.acceptToken(term, n)
}, {contextual: true})

// ---- surface types ----------------------------------------------------------------------

/** Mnemonic after the surface number (and optional transformation): so, c/x, rpp ... */
export const surfaces = new ExternalTokenizer((input, stack) => {
  if (!isLetter(input.next) || !stack.canShift(UnknownSurface)) return
  let n = 0
  while (isLetter(input.peek(n))) n++
  if (input.peek(n) === SLASH && isLetter(input.peek(n + 1)) && !isLetter(input.peek(n + 2))) n += 2
  const kind = SURFACE_TYPES[input.read(input.pos, input.pos + n).toLowerCase()]
  input.acceptToken(kind === "macrobody" ? MacrobodyType : kind ? SurfaceType : UnknownSurface, n)
}, {contextual: true})

// ---- words -----------------------------------------------------------------------------

/**
 * Length of the library suffix starting at the '.' at offset `dot`, like the
 * `.80c` in `1001.80c` or `.10t` in `lwtr.10t`; 0 if it isn't one. Careful not
 * to claim decimals with an exponent (`1.00e-5`, `1.00d5`).
 */
function librarySuffix(input, dot) {
  let j = dot + 1
  while (isDigit(input.peek(j))) j++
  const digits = j - dot - 1
  if (digits < 2 || digits > 3) return 0
  const letters0 = j
  while (isLetter(input.peek(j))) j++
  const letters = j - letters0
  if (letters < 1 || letters > 2) return 0
  const next = input.peek(j)
  if (isWordChar(next)) return 0
  const l = input.peek(letters0) | 32
  if (letters === 1 && (l === 101 || l === 100) && (next === PLUS || next === MINUS)) return 0 // e / d exponent
  return j
}

/** Does the current line start with the word `mode`? */
function onModeCard(input) {
  const s = lineStart(input)
  let k = s
  while (input.peek(k) === SP && k - s < 5) k++
  const w = "mode"
  for (let i = 0; i < 4; i++) if ((input.peek(k + i) | 32) !== w.charCodeAt(i)) return false
  return !isWordChar(input.peek(k + 4))
}

/** Is `lower` a flag of the card whose name starts the current line (si1 L ..., f4:n 1 2 T)? */
function flagOnLine(input, lower) {
  let k = lineStart(input), cols = 0
  const s = k
  while (input.peek(k) === SP && cols < 5) { k++; cols++ }
  if (cols >= 5) return false // continuation line: the card name is on an earlier line
  while (input.peek(k) === 42 || input.peek(k) === PLUS) k++ // '*' or '+' prefix
  const a = k
  while (isLetter(input.peek(k))) k++
  if (k === a || k > 0) return false
  const flags = CARD_FLAGS[input.read(input.pos + a, input.pos + k).toLowerCase()]
  return !!flags && flags.has(lower) && s <= a
}

/** The keyword in `key =` right before the current position ("" if the previous token isn't an '='). */
function keyBeforeEquals(input) {
  let k = -1
  while (input.peek(k) === SP || input.peek(k) === TAB) k--
  if (input.peek(k) !== EQ) return ""
  k--
  while (input.peek(k) === SP || input.peek(k) === TAB) k--
  const end = k
  while (isWordChar(input.peek(k))) k--
  return end > k ? input.read(input.pos + k + 1, input.pos + end + 1).toLowerCase() : ""
}

/** Is the previous non-blank thing on the line a number or a data shorthand (`1 R`, `2 4R R`)? */
function followsNumber(input) {
  let k = -1
  while (input.peek(k) === SP || input.peek(k) === TAB) k--
  const c = input.peek(k)
  if (isDigit(c) || c === DOT) return true
  const l = c | 32
  return (l === 114 || l === 105 || l === 109 || l === 106) && !isLetter(input.peek(k - 1))
}

// The digits glued to a card name get a term that tells what they number.
const ID_TERMS = [MaterialId, TallyId, DistId, TransformId, CardId]

function cardId(input, stack) {
  if (!isLetter(input.peek(-1))) return false
  for (const term of ID_TERMS) {
    if (!stack.canShift(term)) continue
    let i = 0
    while (isDigit(input.peek(i))) i++
    input.acceptToken(term, i)
    return true
  }
  return false
}

function digitWord(input, stack) {
  if (cardId(input, stack)) return

  let i = 0
  while (isDigit(input.peek(i))) i++
  const c = input.peek(i)

  // Library id without a ZAID: the 80c in nlib=80c
  if (i >= 2 && i <= 3 && isLetter(c) && !isWordChar(input.peek(i + 1)) && stack.canShift(LibraryId) &&
      keyBeforeEquals(input).endsWith("lib")) {
    input.acceptToken(LibraryId, i + 1)
    return
  }

  if (c === DOT) { // 1001.80c, or a plain decimal for the built-in number token
    const len = librarySuffix(input, i)
    if (len && stack.canShift(LibraryId)) input.acceptToken(LibraryId, len)
    return
  }
  // Input shorthand: 3r (repeat), 2i (interpolate), 5m (multiply), 4j (jump), 2log, 2ilog
  if (c >= 0 && stack.canShift(Shorthand)) {
    const l = c | 32
    if ((l === 114 || l === 105 || l === 109 || l === 106) && !isWordChar(input.peek(i + 1))) { // r i m j
      input.acceptToken(Shorthand, i + 1)
      return
    }
    if (l === 105 && (input.peek(i + 1) | 32) === 108 && (input.peek(i + 2) | 32) === 111 &&
        (input.peek(i + 3) | 32) === 103 && !isWordChar(input.peek(i + 4))) { // ilog
      input.acceptToken(Shorthand, i + 4)
      return
    }
    if (l === 108 && (input.peek(i + 1) | 32) === 111 && (input.peek(i + 2) | 32) === 103 &&
        !isWordChar(input.peek(i + 3))) { // log
      input.acceptToken(Shorthand, i + 3)
      return
    }
  }
  // A lone 0 right after the cell number: a void cell, which has no density.
  if (i === 1 && input.next === 48 && !isLetter(c) && c !== UNDERSCORE && stack.canShift(VoidMaterial)) {
    input.acceptToken(VoidMaterial, 1)
  }
}

const BARE_CELL_KEY = /^(?:tmp|wwn)\d*$/  // TMP and WWN may list their values without '=' (manual 5.2)
const DIST_REF = /^d\d+$/                  // d1: a reference to a source distribution
const SHORTHAND_WORDS = new Set(["r", "i", "m", "log", "ilog"])

function letterWord(input, stack) {
  let w = 0
  while (isWordChar(input.peek(w))) w++

  // Table names that contain '-' and a library suffix: lwtr.10t, h-h2o.20t
  let x = w
  while (isWordChar(input.peek(x)) || input.peek(x) === MINUS) x++
  if (input.peek(x) === DOT) {
    const len = librarySuffix(input, x)
    if (len && stack.canShift(LibraryId)) { input.acceptToken(LibraryId, len); return }
  }

  // A keyword is a word followed by '=' (optionally with a particle list
  // between: imp:n,p=1).
  let i = w
  while (input.peek(i) === SP || input.peek(i) === TAB) i++
  let isParam = false
  const c = input.peek(i)
  if (c === EQ) {
    isParam = true
  } else if (c === COLON && i === w) {
    let j = i + 1
    while (isLetter(input.peek(j)) || input.peek(j) === COMMA || input.peek(j) === HASH) j++
    if (j > i + 1) {
      while (input.peek(j) === SP || input.peek(j) === TAB) j++
      isParam = input.peek(j) === EQ
    }
  }

  if (isParam) {
    input.acceptToken(stack.canShift(CellKey) ? CellKey : stack.canShift(ParamName) ? ParamName : Name, w)
    return
  }

  const lower = input.read(input.pos, input.pos + w).toLowerCase()
  if (BARE_CELL_KEY.test(lower) && stack.canShift(CellKey)) { input.acceptToken(CellKey, w); return }
  if (lower === "j" && stack.canShift(Shorthand)) { input.acceptToken(Shorthand, 1); return }
  if (lower === "like" && stack.canShift(Like)) { input.acceptToken(Like, w); return }
  if (lower === "but" && stack.canShift(But)) { input.acceptToken(But, w); return }
  if (DIST_REF.test(lower) && stack.canShift(DistRef)) { input.acceptToken(DistRef, w); return }
  if (SHORTHAND_WORDS.has(lower) && stack.canShift(Shorthand) && followsNumber(input)) {
    input.acceptToken(Shorthand, w)
    return
  }
  if (w === 1 && PARTICLE_SYMBOLS.has(lower) && stack.canShift(ParticleName) &&
      (onModeCard(input) || keyBeforeEquals(input) === "par")) {
    input.acceptToken(ParticleName, 1)
    return
  }
  if (stack.canShift(EnumValue) && (ENUM_WORDS.has(lower) || (w <= 3 && flagOnLine(input, lower)))) {
    input.acceptToken(EnumValue, w)
    return
  }
  input.acceptToken(Name, w)
}

// Particle symbols that are not letters (manual Table 4.3), plus '#' for heavy ions.
const PARTICLE_PUNCT = new Set("|!<>/%^_~@*?+-#".split("").map(ch => ch.charCodeAt(0)))
const isParticleChar = ch => isLetter(ch) || PARTICLE_PUNCT.has(ch)

/** `n,p` after the ':' of `imp:n,p=1` / `f4:n,p`. */
function particleList(input) {
  let n = 0
  for (;;) {
    const ch = input.peek(n)
    if (isParticleChar(ch)) n++
    else if (ch === COMMA && n > 0 && isParticleChar(input.peek(n + 1))) n++
    else break
  }
  if (n) input.acceptToken(ParticleList, n)
}

/** A '-' or '+' directly in front of a surface number inside a cell's geometry: the surface's sense. */
function sense(input, stack) {
  const n = input.peek(1)
  if (!isDigit(n) && !(n === DOT && isDigit(input.peek(2)))) return
  const term = input.next === MINUS ? SenseNeg : SensePos
  if (stack.canShift(term)) input.acceptToken(term, 1)
}

/** The value of `file=`: a path, up to the next blank or '$'. */
function filePath(input) {
  let n = 0
  for (;;) {
    const ch = input.peek(n)
    if (isBlankOrEnd(ch) || ch === DOLLAR) break
    n++
  }
  if (n) input.acceptToken(FilePath, n)
}

const LBRACE = 123, RBRACE = 125

/**
 * A parameter study's placeholder: {name} or {name:format}, optionally signed (-{rho}),
 * name = [A-Za-z0-9_][A-Za-z0-9_-]*; {{ and }} are literal braces, never one. Its length,
 * or 0.
 */
export function placeholderLength(input) {
  let i = 0
  if (input.next === MINUS || input.next === PLUS) i = 1
  if (input.peek(i) !== LBRACE || input.peek(i + 1) === LBRACE || input.peek(i - 1) === LBRACE) return 0
  let j = i + 1
  if (!isWordChar(input.peek(j))) return 0
  while (isWordChar(input.peek(j)) || input.peek(j) === MINUS) j++
  if (input.peek(j) === COLON) {
    j++
    for (let ch = input.peek(j); ch >= 0 && ch !== LBRACE && ch !== RBRACE && ch !== NL; ch = input.peek(++j)) {}
  }
  if (input.peek(j) !== RBRACE || input.peek(j + 1) === RBRACE) return 0
  return j + 1
}

export const words = new ExternalTokenizer((input, stack) => {
  const ch = input.next
  if ((ch === LBRACE || ((ch === MINUS || ch === PLUS) && input.peek(1) === LBRACE)) &&
      stack.canShift(Placeholder)) {
    const n = placeholderLength(input)
    if (n) { input.acceptToken(Placeholder, n); return }
  }
  if (stack.canShift(ParticleList) && input.peek(-1) === COLON) particleList(input)
  else if (stack.canShift(FilePath) && ch !== DOLLAR && !isBlankOrEnd(ch) && keyBeforeEquals(input) === "file") filePath(input)
  else if (isDigit(ch)) digitWord(input, stack)
  else if (isLetter(ch) || ch === UNDERSCORE) letterWord(input, stack)
  else if (ch === MINUS || ch === PLUS) sense(input, stack)
  else if (ch === COLON) { if (stack.canShift(UnionOp)) input.acceptToken(UnionOp, 1) }
  else if (ch === HASH) { if (stack.canShift(ComplementOp)) input.acceptToken(ComplementOp, 1) }
}, {contextual: true})
