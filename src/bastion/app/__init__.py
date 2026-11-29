"""The desktop app: a pywebview window (HTML/CSS/JS) talking directly to Python.

No web server is involved: the page is handed to the window as one HTML string, and
JavaScript calls the Python methods of `api.Api` through pywebview's native bridge.
"""
