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


class Dashequationeditor(Component):
    """A Dashequationeditor component.
EquationEditor is a LaTeX equation editor (based on MathQuill) for Dash.
It wraps the `equation-editor-react` package. Type an equation and the
LaTeX source is available in the `value` prop; set `value` from a callback
to load an equation into the editor.

Keyword arguments:

- id (string; optional):
    The ID used to identify this component in Dash callbacks.

- autoCommands (string; default 'pi theta sqrt sum prod alpha beta gamma rho'):
    Space-separated list of commands that only need to be typed with a
    backslash in front of them to be converted, e.g. \"pi theta sqrt
    sum\". Each name must be letters only and at least two characters
    long. An empty value falls back to the default list.

- autoOperatorNames (string; default 'sin cos tan'):
    Space-separated list of operator names that are rendered upright
    when typed, e.g. \"sin cos tan\". Same format as `autoCommands`.
    An empty value falls back to the default list.

- className (string; optional):
    CSS class name applied to the wrapping div.

- n_submit (number; default 0):
    Number of times Enter has been pressed inside the editor.

- spaceBehavesLikeTab (boolean; default False):
    If True, the space bar moves the cursor out of the current block
    (like Tab) instead of inserting a space.

- value (string; default ''):
    The content of the editor as a LaTeX string. Updated as the user
    types. Setting it from a callback replaces the editor's content."""
    _children_props: typing.List[str] = []
    _base_nodes = ['children']
    _namespace = 'dashequationeditor'
    _type = 'Dashequationeditor'


    def __init__(
        self,
        id: typing.Optional[typing.Union[str, dict]] = None,
        className: typing.Optional[str] = None,
        style: typing.Optional[typing.Any] = None,
        value: typing.Optional[str] = None,
        autoCommands: typing.Optional[str] = None,
        autoOperatorNames: typing.Optional[str] = None,
        spaceBehavesLikeTab: typing.Optional[bool] = None,
        n_submit: typing.Optional[NumberType] = None,
        **kwargs
    ):
        self._prop_names = ['id', 'autoCommands', 'autoOperatorNames', 'className', 'n_submit', 'spaceBehavesLikeTab', 'style', 'value']
        self._valid_wildcard_attributes =            []
        self.available_properties = ['id', 'autoCommands', 'autoOperatorNames', 'className', 'n_submit', 'spaceBehavesLikeTab', 'style', 'value']
        self.available_wildcard_properties =            []
        _explicit_args = kwargs.pop('_explicit_args')
        _locals = locals()
        _locals.update(kwargs)  # For wildcard attrs and excess named props
        args = {k: _locals[k] for k in _explicit_args}

        super(Dashequationeditor, self).__init__(**args)

setattr(Dashequationeditor, "__init__", _explicitize_args(Dashequationeditor.__init__))
