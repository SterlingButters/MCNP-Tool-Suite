% Auto-generated: do not edit by hand
\name{dashequationeditor}

\alias{dashequationeditor}

\title{Dashequationeditor component}

\description{
EquationEditor is a LaTeX equation editor (based on MathQuill) for Dash. It wraps the `equation-editor-react` package. Type an equation and the LaTeX source is available in the `value` prop; set `value` from a callback to load an equation into the editor.
}

\usage{
dashequationeditor(id=NULL, autoCommands=NULL, autoOperatorNames=NULL,
className=NULL, n_submit=NULL, spaceBehavesLikeTab=NULL,
style=NULL, value=NULL)
}

\arguments{
\item{id}{Character. The ID used to identify this component in Dash callbacks.}

\item{autoCommands}{Character. Space-separated list of commands that only need to be typed with a
backslash in front of them to be converted, e.g. "pi theta sqrt sum".
Each name must be letters only and at least two characters long. An
empty value falls back to the default list.}

\item{autoOperatorNames}{Character. Space-separated list of operator names that are rendered upright when
typed, e.g. "sin cos tan". Same format as `autoCommands`. An empty
value falls back to the default list.}

\item{className}{Character. CSS class name applied to the wrapping div.}

\item{n_submit}{Numeric. Number of times Enter has been pressed inside the editor.}

\item{spaceBehavesLikeTab}{Logical. If true, the space bar moves the cursor out of the current block
(like Tab) instead of inserting a space.}

\item{style}{Named list. Inline styles applied to the wrapping div.}

\item{value}{Character. The content of the editor as a LaTeX string. Updated as the user types.
Setting it from a callback replaces the editor's content.}
}

\value{named list of JSON elements corresponding to React.js properties and their values}

