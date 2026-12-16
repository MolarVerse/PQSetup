PQSetup screenshots

Browser captures, 2026-12-16, PQSetup 0.11.0 from PyPI, started with
  pqsetup serve --no-browser
and its built-in water example. Captured with headless Chromium 155 on Linux.
Each view exists as -light.png and -dark.png (theme set with the browser
color scheme and the 'pq-theme' key). Files are 256-color PNGs to keep them
small. PQ and DFTB+ with xTB support were installed, so all checks pass.

workspace-*: initial page, 1280 x 800.
structure-3d-*: 3D pressed in Structure, 1280 x 800.
run-plan-*: Runs set to 3, Equilibration on, scrolled to Run, 1280 x 800.
input-review-*: same plan, scrolled to Review, 1280 x 800.
phone-workspace-*: initial page, 390 x 844.

In the manual, give the light image the class only-light and the dark image
only-dark; the page then shows the one that matches its theme.
