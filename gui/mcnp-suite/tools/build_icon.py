"""Builds the suite's icon files from the SVG below (run from the mcnp-suite folder):

    python tools/build_icon.py

    mcnp_suite/icons/icon.svg        the source
    mcnp_suite/icons/icon.png        512 px, full bleed       (Linux window icon, splash)
    mcnp_suite/icons/icon.ico        16-256 px                (Windows window and taskbar)
    mcnp_suite/icons/icon-macos.png  1024 px, macOS margins   (the Dock)
    mcnp_suite/assets/favicon.ico    16-64 px                 (the browser tab)

A particle's track through a cell: it enters, collides (the dots: cyan, magenta) and
leaves, drawn in the Nebula theme's colours. Needs Playwright's Chromium (the tests use it)
and Pillow.
"""
from __future__ import annotations

import io
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ICONS = ROOT / "mcnp_suite" / "icons"


def svg(inset: float = 0.0) -> str:
    """The icon on a 1024 canvas; ``inset`` px of empty margin on each side (the macOS
    grid puts an 824 px rounded square in the 1024 canvas)."""
    s = (1024 - 2 * inset) / 1024
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024" width="1024" height="1024">
  <defs>
    <radialGradient id="bg" cx="0.32" cy="0.28" r="0.95">
      <stop offset="0" stop-color="#3a2766"/><stop offset="0.55" stop-color="#1d1338"/>
      <stop offset="1" stop-color="#100B24"/>
    </radialGradient>
    <radialGradient id="glowM" cx="0.82" cy="0.86" r="0.55">
      <stop offset="0" stop-color="#EF52B5" stop-opacity="0.45"/>
      <stop offset="1" stop-color="#EF52B5" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="glowC" cx="0.12" cy="0.10" r="0.5">
      <stop offset="0" stop-color="#35DDEB" stop-opacity="0.30"/>
      <stop offset="1" stop-color="#35DDEB" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="track" x1="0" y1="1" x2="1" y2="0">
      <stop offset="0" stop-color="#35DDEB"/><stop offset="0.5" stop-color="#F3EAFF"/>
      <stop offset="1" stop-color="#EF52B5"/>
    </linearGradient>
    <clipPath id="sq"><rect width="1024" height="1024" rx="228"/></clipPath>
  </defs>
  <g transform="translate({inset} {inset}) scale({s})">
    <g clip-path="url(#sq)">
      <rect width="1024" height="1024" fill="url(#bg)"/>
      <rect width="1024" height="1024" fill="url(#glowM)"/>
      <rect width="1024" height="1024" fill="url(#glowC)"/>
    </g>
    <rect x="6" y="6" width="1012" height="1012" rx="224" fill="none"
          stroke="#9855FF" stroke-opacity="0.55" stroke-width="12"/>
    <circle cx="512" cy="512" r="292" fill="#9855FF" fill-opacity="0.10"
            stroke="#9855FF" stroke-width="40"/>
    <polyline points="92,812 380,640 318,392 612,318 706,600 876,626" fill="none"
              stroke="url(#track)" stroke-width="34" stroke-linecap="round"
              stroke-linejoin="round"/>
    <polygon points="958,640 885,581 868,669" fill="#EF52B5"/>
    <circle cx="380" cy="640" r="46" fill="#35DDEB"/>
    <circle cx="318" cy="392" r="40" fill="#EF52B5"/>
    <circle cx="612" cy="318" r="46" fill="#35DDEB"/>
    <circle cx="706" cy="600" r="40" fill="#EF52B5"/>
  </g>
</svg>"""


def render(svg_text: str, size: int = 1024) -> bytes:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport={"width": size, "height": size})
        page.set_content(f"<html><body style='margin:0;background:transparent'>{svg_text}"
                         "</body></html>")
        png = page.locator("svg").screenshot(omit_background=True)
        b.close()
    return png


def main():
    from PIL import Image
    ICONS.mkdir(parents=True, exist_ok=True)
    (ICONS / "icon.svg").write_text(svg())
    full = Image.open(io.BytesIO(render(svg()))).convert("RGBA")
    mac = Image.open(io.BytesIO(render(svg(inset=100)))).convert("RGBA")
    full.resize((512, 512), Image.LANCZOS).save(ICONS / "icon.png", optimize=True)
    mac.save(ICONS / "icon-macos.png", optimize=True)
    full.save(ICONS / "icon.ico", sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
    full.save(ROOT / "mcnp_suite" / "assets" / "favicon.ico",
              sizes=[(n, n) for n in (16, 32, 48, 64)])
    for f in sorted(ICONS.iterdir()):
        print(f"{f.stat().st_size:>8,d}  {f.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
