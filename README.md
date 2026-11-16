# House Studio

Turn a drawing of the front of a house into a laser-cut kit: front, back, walls that bend round curves
(living hinge), a roof, a floor, plus chimneys, porches, towers and pointed caps.

**Use it:** https://feralucce.github.io/house-studio/ (and read the [How to](https://feralucce.github.io/house-studio/howto.html)).

It runs entirely in your browser. The house generator is Python, run by
[Pyodide](https://pyodide.org) in your browser, so there's no server, and your drawings never leave your computer.
The first visit downloads the Python tools (about 25 MB); after that it starts quickly.

## Run it yourself

Any static web server works:

```
python -m http.server 8000
```

then open http://localhost:8000.

## What's here

- `index.html`: the studio page. `howto.html`: the guide.
- `api.js`: answers the page's requests from the house generator, and keeps your drawings and saved
  configurations in your browser.
- `worker.js`: loads Pyodide and the generator, off the page's main thread.
- `py/`: the generator's Python source, built on [boxes.py](https://github.com/florianfesti/boxes);
  `py.zip` is the same files, as the browser loads them.
- `vendor/`: [three.js](https://threejs.org) for the 3D view (MIT licence).

This site is generated from the House studio in a larger boxes.py studio, so make changes there.

## Licence

GNU General Public License v3, as boxes.py is: see `LICENSE.txt`.
