import dashequationeditor
# from sympy.parsing.latex import 
from latex2sympy2 import latex2sympy
from scipy.optimize import curve_fit
from dash import Dash, callback, html, Input, Output, dcc, dash_table
import sympy as sp
import numpy as np 
import plotly.graph_objects as go
import pandas as pd

# load data
# map columns to variables
# make 3 plots: the scipy fit, the manual, and the raw data
# add symbolic regressor


x_dat = np.linspace(0, 1, 100)
y_dat = np.exp(-0.01*x_dat) + np.random.rand(len(x_dat))
data = np.columnstack([x_dat, y_dat])
data = pd.DataFrame(data, columns=['x', 'y'])

plts = [go.Scatter(x=x_dat, y=y_dat, name='raw')]

app = Dash(__name__)


app.layout = html.Div([
    dashequationeditor.Dashequationeditor(
        id='expr',
        value='\\frac{x}{y}',
    ),
    
    dcc.Dropdown(), # Independent variables (2 max - after that don't let user select any more)
                    # Plot selector (surface/contour/heatmap for 2D, scatter for 1D)
    # UI element to assign independent variables to data columns
    
    dash_table(),
    # Once indpendent variables are chosen show the fit parameter inouts (updated with callback)
    # Report R2 and covariance 
    
    dcc.Graph(id='output')
])



@callback(Output('output', 'figure'), 
          Input('expr', 'value')
)
def display_output(latex_str):
    
    # Convert to a SymPy expression
    expr = latex2sympy(latex_str)

    try:
        print("SymPy Expression:", expr)          # Output: Derivative(x**2 + sin(x), x)
        print("Evaluated Result:", expr.doit())   # Output: 2*x + cos(x)
        print(latex_str)
        
        # python_code = sp.pycode(expr.doit())
        # print("Python syntax string:", python_code) # Output: 2*x + math.cos(x)

        # 2. Turn it into an executable Python function
        f = sp.lambdify(sp.Symbol('x'), expr.doit(), "numpy")
        print("Executed for x=0:", f(0))  
        
        syms = expr.free_symbols
        
        popt, pcov = curve_fit(f, x_dat, y_dat, p0=[])
        
    except Exception as err: print (err)
    
    
    return 'You have entered {}'.format(latex_str)


if __name__ == '__main__':
    app.run(debug=True)
