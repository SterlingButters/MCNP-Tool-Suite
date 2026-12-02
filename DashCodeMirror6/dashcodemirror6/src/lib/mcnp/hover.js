// Hover documentation tooltip built on describe.js.
import {hoverTooltip} from "@codemirror/view"
import {analyse} from "./analysis.js"
import {describeAt} from "./describe.js"

function render(d) {
  const dom = document.createElement("div")
  dom.className = "cm-mcnp-hover"
  const add = (cls, text) => {
    const el = document.createElement("div")
    el.className = cls
    el.textContent = text // never innerHTML: deck text can end up in the strings
    dom.appendChild(el)
  }
  add("cm-mcnp-hover-heading", d.heading)
  if (d.sub) add("cm-mcnp-hover-sub", d.sub)
  for (const line of d.body) add("cm-mcnp-hover-line", line)
  return {dom}
}

/** @param {{hoverTime?: number}} [options] */
export function mcnpHover({hoverTime = 350} = {}) {
  return hoverTooltip((view, pos, side) => {
    const at = side < 0 ? pos - 1 : pos // the character under the pointer
    if (at < 0 || at >= view.state.doc.length) return null
    try {
      const {text, scan} = analyse(view.state.doc)
      const d = describeAt(text, at, scan)
      if (!d) return null
      return {pos: d.from, end: d.to, above: true, create: () => render(d)}
    } catch (e) {
      return null // unknown syntax means no tooltip, never an error
    }
  }, {hoverTime})
}
