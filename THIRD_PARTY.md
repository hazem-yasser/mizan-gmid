# Third-party software

Nothing below is copied into this project. Install each part yourself.

| Part | Used for | Licence |
|---|---|---|
| ngspice 45.2 | Circuit simulation, started as a separate program | Mostly BSD; some files differ. Read the COPYING file of your copy |
| SkyWater SKY130 PDK | Transistor models | Apache 2.0 |
| plotly.js 2.12.1 | Charts in the browser, served from the `plotly` Python package | MIT |
| NumPy, SciPy, Numba | Calculation | BSD |
| Flask | Local web server | BSD 3-Clause |
| plotly (Python) | Supplies plotly.js | MIT |
| pytest | Tests | MIT |

The Python, plotly.js and PDK licences were read from the installed files. The ngspice licence was not
checked against its files: check it before you ship a copy of ngspice with the app.
