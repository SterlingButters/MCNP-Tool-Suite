# AUTO GENERATED FILE - DO NOT EDIT

export dashequationeditor

"""
    dashequationeditor(;kwargs...)

A Dashequationeditor component.
EquationEditor is a LaTeX equation editor (based on MathQuill) for Dash.
It wraps the `equation-editor-react` package. Type an equation and the
LaTeX source is available in the `value` prop; set `value` from a callback
to load an equation into the editor.
Keyword arguments:
- `id` (String; optional): The ID used to identify this component in Dash callbacks.
- `autoCommands` (String; optional): Space-separated list of commands that only need to be typed with a
backslash in front of them to be converted, e.g. "pi theta sqrt sum".
Each name must be letters only and at least two characters long. An
empty value falls back to the default list.
- `autoOperatorNames` (String; optional): Space-separated list of operator names that are rendered upright when
typed, e.g. "sin cos tan". Same format as `autoCommands`. An empty
value falls back to the default list.
- `className` (String; optional): CSS class name applied to the wrapping div.
- `n_submit` (Real; optional): Number of times Enter has been pressed inside the editor.
- `spaceBehavesLikeTab` (Bool; optional): If true, the space bar moves the cursor out of the current block
(like Tab) instead of inserting a space.
- `style` (Dict; optional): Inline styles applied to the wrapping div.
- `value` (String; optional): The content of the editor as a LaTeX string. Updated as the user types.
Setting it from a callback replaces the editor's content.
"""
function dashequationeditor(; kwargs...)
        available_props = Symbol[:id, :autoCommands, :autoOperatorNames, :className, :n_submit, :spaceBehavesLikeTab, :style, :value]
        wild_props = Symbol[]
        return Component("dashequationeditor", "Dashequationeditor", "dashequationeditor", available_props, wild_props; kwargs...)
end

