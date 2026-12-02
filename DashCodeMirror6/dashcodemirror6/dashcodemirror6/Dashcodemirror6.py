# AUTO GENERATED FILE - DO NOT EDIT

import typing  # noqa: F401
from typing_extensions import TypedDict, NotRequired, Literal # noqa: F401
from dash.development.base_component import Component, _explicitize_args
try:
    from dash.types import NumberType  # noqa: F401
except ImportError:
    # Backwards compatibility for dash<=4.1.0
    if typing.TYPE_CHECKING:
        raise
    NumberType = typing.Union[  # noqa: F401
        typing.SupportsFloat, typing.SupportsInt, typing.SupportsComplex
    ]

ComponentSingleType = typing.Union[str, int, float, Component, None]
ComponentType = typing.Union[
    ComponentSingleType,
    typing.Sequence[ComponentSingleType],
]


class Dashcodemirror6(Component):
    """A Dashcodemirror6 component.
Dashcodemirror is a CodeMirror 6 editor for Dash with first-class support
for MCNP input decks: syntax highlighting (a Lezer grammar), snippets and
autocompletion for cards and keywords, hover documentation, diagnostics,
folding and card-aware indentation.

The editor text is exposed as the `value` prop. Read it in a callback with
`Input('my-editor', 'value')`, or write to it from a callback with
`Output('my-editor', 'value')`. For MCNP decks each section of the deck is
also a prop of its own (`title`, `cells`, `surfaces`, `physics`,
`materials`, `sdef`, `tallies`, `variance`, `termination`): read or write
just that part. Problems found in the deck are exposed as `diagnostics`.

Keyword arguments:

- id (string; optional):
    The ID used to identify this component in Dash callbacks.

- cells (string; optional):
    MCNP decks only. The cell cards: the whole cell block, minus the
    `Cell Specification` banner.

- className (string; optional):
    CSS class name for the wrapper element.

- completion (boolean; default True):
    Offer autocompletion: card names with snippets, keywords and
    values for each card, particle designators, surface types and
    macrobodies, cell keywords. Opens while typing, or with
    Ctrl-Space.

- debounce (number; default 300):
    Milliseconds to wait after the last keystroke before updating
    `value` (and so triggering callbacks). 0 updates on every
    keystroke. Pending edits are always sent immediately when the
    editor loses focus.

- defaultValue (string; optional):
    The text a new editor starts with when `value` is not set. Leave
    it out for the built-in starter deck (`language=\"mcnp\"`) or an
    empty editor (any other language). Only read when the editor is
    created.

- diagnostics (list of dicts; optional):
    Read-only output: the problems found by the deck checker (when
    `lint` is on), at most 200, as a list of `{line, column, severity,
    message}` where severity is \"error\", \"warning\" or \"info\".

    `diagnostics` is a list of dicts with keys:

    - line (number; optional)

    - column (number; optional)

    - severity (string; optional)

    - message (string; optional)

- enforceColumns (boolean; default True):
    Refuse typed characters that would push a line past `maxColumns`.
    Only typing is refused: deleting, Enter, paste and your own
    callbacks always go through, and whatever is too long is flagged
    in `diagnostics`.

- foldGutter (boolean; default True):
    Show fold markers in the gutter. Cards, blocks, the message block
    and trailing text can be folded.

- height (string; default '400px'):
    CSS height of the editor, e.g. \"400px\" or \"60vh\". Use \"auto\"
    to grow with the content.

- hover (boolean; default True):
    Show documentation for the card, keyword, argument, surface or
    cell under the mouse pointer.

- language (string; default 'mcnp'):
    Language support. \"mcnp\" enables the MCNP grammar, completion,
    hover documentation and diagnostics. Any other value (e.g.
    \"plaintext\") shows unhighlighted text.

- lineNumbers (boolean; default True):
    Show line numbers in the gutter.

- lineWrapping (boolean; default False):
    Wrap long lines instead of scrolling horizontally.

- lint (boolean; default True):
    Check the deck as you type (over-long lines, duplicate or
    undefined cells, surfaces and materials, unknown cards) and report
    the results in `diagnostics`.

- materials (string; optional):
    MCNP decks only. The data cards under the `Material Specification`
    banner (M, MT, MX ...).

- maxColumns (number; default 128):
    The line width limit, in columns (a tab counts up to 8, as in
    MCNP). Longer lines are reported as errors in `diagnostics`, a
    ruler marks the limit, and typed characters that would go past it
    are refused (see `enforceColumns`). MCNP6 reads 128 columns
    (manual section 4.4.1), the default; MCNP5 only 80. 0 turns the
    check, the ruler and the limit off.

- physics (string; optional):
    MCNP decks only. The data cards under the `Physics Specification`
    banner (MODE, PHYS, CUT ...).

- readOnly (boolean; default False):
    If True, the text can be selected and copied but not edited.

- ruler (boolean; default True):
    Draw a thin vertical line after the last allowed column
    (`maxColumns`).

- sdef (string; optional):
    MCNP decks only. The data cards under the `SDEF Specification`
    banner (SDEF, SI, SP, SB, DS ...).

- surfaces (string; optional):
    MCNP decks only. The surface cards: the whole surface block, minus
    the `Surface Specification` banner.

- tabSize (number; default 4):
    Width of a tab character, in spaces.

- tallies (string; optional):
    MCNP decks only. The data cards under the `Tally Specification`
    banner (F, E, T, FM, FC, FMESH ...).

- termination (string; optional):
    MCNP decks only. The data cards under the `Termination
    Specification` banner (NPS, CTME, ...).

- theme (string; default 'one-dark'):
    Colour theme: \"one-dark\" (or \"dark\") and \"one-light\" (or
    \"light\").

- title (string; optional):
    MCNP decks only. The title card (first line of the deck, after the
    optional message block). Read it in a callback, or set it from one
    to replace just the title.  This and the section props below are
    views of `value`: each one is the text under one banner comment
    (`c ------ Cell Specification -----`), without the banner line.
    Typing in the editor updates the ones that changed; setting one
    from a callback rewrites only that part of the deck. Blank lines
    are removed from what you set (in a deck a blank line ends a
    block), and a section the deck lacks is added with its banner.

- value (string; optional):
    The editor text. Updated as the user types (see `debounce`); set
    it from a callback to replace the contents. If you do not set it,
    the editor starts with `defaultValue` (for MCNP: a starter deck
    with a title and section banners) and `value` is filled in with
    that text; set `value=\"\"` for an empty editor.

- variance (string; optional):
    MCNP decks only. The data cards under the `Variance Reduction
    Specification` banner (IMP, WWE, WWN, EXT, ...).

- width (string; default '100%'):
    CSS width of the editor, e.g. \"100%\" or \"640px\"."""
    _children_props: typing.List[str] = []
    _base_nodes = ['children']
    _namespace = 'dashcodemirror6'
    _type = 'Dashcodemirror6'
    Diagnostics = TypedDict(
        "Diagnostics",
            {
            "line": NotRequired[NumberType],
            "column": NotRequired[NumberType],
            "severity": NotRequired[str],
            "message": NotRequired[str]
        }
    )


    def __init__(
        self,
        id: typing.Optional[typing.Union[str, dict]] = None,
        value: typing.Optional[str] = None,
        defaultValue: typing.Optional[str] = None,
        title: typing.Optional[str] = None,
        cells: typing.Optional[str] = None,
        surfaces: typing.Optional[str] = None,
        physics: typing.Optional[str] = None,
        materials: typing.Optional[str] = None,
        sdef: typing.Optional[str] = None,
        tallies: typing.Optional[str] = None,
        variance: typing.Optional[str] = None,
        termination: typing.Optional[str] = None,
        language: typing.Optional[str] = None,
        theme: typing.Optional[str] = None,
        readOnly: typing.Optional[bool] = None,
        lineNumbers: typing.Optional[bool] = None,
        lineWrapping: typing.Optional[bool] = None,
        foldGutter: typing.Optional[bool] = None,
        tabSize: typing.Optional[NumberType] = None,
        completion: typing.Optional[bool] = None,
        hover: typing.Optional[bool] = None,
        lint: typing.Optional[bool] = None,
        maxColumns: typing.Optional[NumberType] = None,
        enforceColumns: typing.Optional[bool] = None,
        ruler: typing.Optional[bool] = None,
        height: typing.Optional[str] = None,
        width: typing.Optional[str] = None,
        debounce: typing.Optional[NumberType] = None,
        diagnostics: typing.Optional[typing.Sequence["Diagnostics"]] = None,
        className: typing.Optional[str] = None,
        style: typing.Optional[typing.Any] = None,
        **kwargs
    ):
        self._prop_names = ['id', 'cells', 'className', 'completion', 'debounce', 'defaultValue', 'diagnostics', 'enforceColumns', 'foldGutter', 'height', 'hover', 'language', 'lineNumbers', 'lineWrapping', 'lint', 'materials', 'maxColumns', 'physics', 'readOnly', 'ruler', 'sdef', 'style', 'surfaces', 'tabSize', 'tallies', 'termination', 'theme', 'title', 'value', 'variance', 'width']
        self._valid_wildcard_attributes =            []
        self.available_properties = ['id', 'cells', 'className', 'completion', 'debounce', 'defaultValue', 'diagnostics', 'enforceColumns', 'foldGutter', 'height', 'hover', 'language', 'lineNumbers', 'lineWrapping', 'lint', 'materials', 'maxColumns', 'physics', 'readOnly', 'ruler', 'sdef', 'style', 'surfaces', 'tabSize', 'tallies', 'termination', 'theme', 'title', 'value', 'variance', 'width']
        self.available_wildcard_properties =            []
        _explicit_args = kwargs.pop('_explicit_args')
        _locals = locals()
        _locals.update(kwargs)  # For wildcard attrs and excess named props
        args = {k: _locals[k] for k in _explicit_args}

        super(Dashcodemirror6, self).__init__(**args)

setattr(Dashcodemirror6, "__init__", _explicitize_args(Dashcodemirror6.__init__))
