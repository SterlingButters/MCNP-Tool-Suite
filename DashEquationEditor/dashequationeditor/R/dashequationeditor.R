# AUTO GENERATED FILE - DO NOT EDIT

#' @export
dashequationeditor <- function(id=NULL, autoCommands=NULL, autoOperatorNames=NULL, className=NULL, n_submit=NULL, spaceBehavesLikeTab=NULL, style=NULL, value=NULL) {
    
    props <- list(id=id, autoCommands=autoCommands, autoOperatorNames=autoOperatorNames, className=className, n_submit=n_submit, spaceBehavesLikeTab=spaceBehavesLikeTab, style=style, value=value)
    if (length(props) > 0) {
        props <- props[!vapply(props, is.null, logical(1))]
    }
    component <- list(
        props = props,
        type = 'Dashequationeditor',
        namespace = 'dashequationeditor',
        propNames = c('id', 'autoCommands', 'autoOperatorNames', 'className', 'n_submit', 'spaceBehavesLikeTab', 'style', 'value'),
        package = 'dashequationeditor'
        )

    structure(component, class = c('dash_component', 'list'))
}
