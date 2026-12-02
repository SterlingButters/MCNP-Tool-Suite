// How the editor text and the Dash props stay in step. Plain JavaScript, no
// React or CodeMirror, so the rules can be tested on their own.
//
// Dash holds a copy of some props (`value`, and for MCNP decks the section
// props: title, cells, surfaces ...). The editor holds the text. A DeckSync
// remembers what Dash was last told or gave us (`sent`), and so can tell
//   - a prop that is merely our own echo, possibly an older one (ignore it),
//   - a prop a Dash callback really changed (apply it to the text),
//   - a prop that is not set at all (no opinion: never clears anything),
//   - what to send to Dash after the text changed (only what differs).

import {DEFAULT_DECK, deckTemplate} from "../mcnp/template.js"
import {SECTION_PROPS, applySections, sectionsOf} from "../mcnp/sections.js"

const given = v => v !== undefined && v !== null

/**
 * The text a new editor starts with: `value` if given, else `defaultValue`,
 * else (MCNP) the starter deck; section props that are given are then put in.
 */
export function startingText(props) {
  const {value, defaultValue, language} = props
  let text
  if (value !== undefined) text = value === null ? "" : value
  else if (given(defaultValue)) text = defaultValue
  else text = language === "mcnp" ? DEFAULT_DECK : ""
  if (language === "mcnp") {
    const set = {}
    for (const k of SECTION_PROPS) if (given(props[k])) set[k] = props[k]
    if (Object.keys(set).length) {
      if (text.trim() === "") text = deckTemplate()
      text = applySections(text, set)
    }
  }
  return text
}

// How many texts sent to Dash can still be on their way back at once.
const IN_FLIGHT = 8
const last = list => list[list.length - 1]

export class DeckSync {
  /** @param {object} props the component's props when it is created */
  constructor(props) {
    this.text = startingText(props)
    // For every prop: the values we sent to Dash (or took from it), newest last.
    // Dash hands each one back as a prop a little later, and with debounce 0 and
    // fast typing the editor can be a few keystrokes ahead of the prop that
    // arrives, so "is this prop our own echo?" means "is it one of these?".
    this.sent = {value: props.value === undefined ? [] : [props.value === null ? "" : props.value]}
    for (const k of SECTION_PROPS) this.sent[k] = given(props[k]) ? [props[k]] : []
  }

  /** Is `v` something we sent for prop `k`? If so, everything sent before it is stale and forgotten. */
  echo(k, v) {
    const at = this.sent[k].lastIndexOf(v)
    if (at < 0) return false
    this.sent[k] = this.sent[k].slice(at)
    return true
  }

  remember(k, v) {
    this.sent[k].push(v)
    if (this.sent[k].length > IN_FLIGHT) this.sent[k].shift()
  }

  /**
   * Props changed. Returns the text the editor should now show, or null if it
   * should be left alone. `current` is the editor's text.
   */
  external(props, current) {
    let text = current
    if (props.value !== undefined) { // undefined: not set, no opinion
      const next = props.value === null ? "" : props.value
      if (!this.echo("value", next)) {
        text = next
        this.sent.value = [next]
      }
    }
    if (props.language === "mcnp") {
      const changed = {}
      for (const k of SECTION_PROPS) if (given(props[k]) && !this.echo(k, props[k])) changed[k] = props[k]
      const keys = Object.keys(changed)
      if (keys.length) {
        if (text.trim() === "") text = deckTemplate()
        text = applySections(text, changed)
        for (const k of keys) this.sent[k] = [changed[k]]
      }
    }
    return text === current ? null : text
  }

  /**
   * The editor text is `text`. Returns the props to send to Dash (only those
   * that differ from what Dash has), or null if there is nothing to send.
   */
  report(text, language) {
    const out = {}
    const dashValue = last(this.sent.value)
    // (an editor that was never given a value and is still empty has nothing to tell)
    if (text !== dashValue && !(dashValue === undefined && text === "")) {
      out.value = text
      this.remember("value", text)
    }
    if (language === "mcnp") {
      const now = sectionsOf(text)
      for (const k of SECTION_PROPS) {
        if (now[k] !== last(this.sent[k])) {
          out[k] = now[k]
          this.remember(k, now[k])
        }
      }
    }
    return Object.keys(out).length ? out : null
  }
}
