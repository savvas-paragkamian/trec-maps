# TREC transects in 3D: the viewer, and how another site holds it

This folder is the source of the pages in `output/web` (`scripts/60_web_3d.py` copies it there, this file
included). The built site is one static folder: nothing in it is computed on a server and no file comes from
another host. The viewer is one custom element, `<trec-block>`, so a page of another site can hold it. This
file says how, with the TREC Data Hub (trec.embl.de) as the case: "3D Maps" in its "Browse" menu, below
"Map search".

## What the built folder holds (`output/web`, 121 MB for the 115 transects)

| file | what |
|---|---|
| `block.js` | the element `<trec-block>` (an ES module; it imports `vendor/three/` and loads `block.css`) |
| `block.css` | the element's styles, read inside its shadow tree only |
| `vendor/three/` | three.js 0.188.0 and its OrbitControls (MIT), 2.2 MB before the server's compression |
| `vendor/plex/`, `fonts.css` | IBM Plex Sans (SIL OFL 1.1) and its `@font-face` rules: optional, see The typeface |
| `sites/index.json` | the list: a row per block that is the home of a site, with the sites joined in it (ID, name, type, events, samples) |
| `sites/<id>.json` | a block's map types and their classes, the events in it (as places of the block: no coordinates), scales and texts |
| `samples/<id>.json` | the names and accessions of the samples of the block's events, read when an event is chosen |
| `blocks/<id>.bin` | the block: heights, classes and light, gzipped (94 MB in all, 0.02 to 3.4 MB each) |
| `figures/<id>.jpg` | the site-report figure of the notes view (23 MB in all) |
| `menu.html` | "3D Maps" as one item (`<a class="dropdown-item">`) for the hub's "Browse" menu |
| `block.html`, `notes.html` | the element on a page of its own |
| `hub.html` | a mock-up: the hub's navbar with "3D Maps" in "Browse", and the element under it |

## The element

```html
<script type="module" src="/maps3d/block.js"></script>
<trec-block></trec-block>
```

What it shows it takes from the address of the page it is on:

| address | view |
|---|---|
| `page` | the list: a row per block with the sites joined in it (a land site, its Tara station, the other sites its block shows), with a filter |
| `page?country=France` | the list of a country (`?q=word` fills the filter); for links from elsewhere, the menu has none |
| `page?id=018-01_st_abbs` | that block, with every event in it |
| `page?id=018-01_st_abbs&site=018-06` | the block with the events of one site alone (a Tara station in its land site's block) |
| `page?site=018-06` | the same, by the site's ID alone: the element looks up the block the site is listed under (a link from the hub's own site or sample pages needs no more than the site ID) |
| `page?id=018-01_st_abbs&view=notes` | its figure, how to read it, the sources |

Attributes, all optional:

| attribute | meaning | default |
|---|---|---|
| `base` | the folder of `sites/`, `blocks/`, `samples/` and `figures/` | the folder of `block.js` |
| `sample-url` | where a sample's name links to; `{id}` is its accession, `{name}` its name (the hub's own sample page can stand here) | the block's own (`events.sample_url` of `config/web.yml`: BioSamples) |
| `page` | the address its own links go to | the page it is on (`location.pathname`) |
| `site`, `view` | what to show, instead of `?id=` and `?view=` | the page's address |
| `standalone` | the page is the element's own: it sets the page's title | off |

Styling from outside, on the element itself:

- `--trec3d-top`: the height of what covers the top of the scrolling page (a fixed navbar: `40px`; default 0): the
  pane of the classes and the events stays in view under it beside the block. Not needed where the element is its
  own scrolling box, as in the mock-up.
- `--trec3d-height`: the height the block view fills at least (default: the window's). Under a fixed navbar
  and footer: `calc(100vh - 65px)`.
- The colours of the head of `block.css` (`--paper`, `--ink`, `--trec`, `--deep`, `--soft`, `--line`, ...).
- `font-family`: the element takes the typeface of its holder.
- Its layout follows its own width (container queries), not the window's: it can stand in a column.

What it does to the page that holds it: it defines the custom element `trec-block` and sets
`window.trecBlock` (the open block, for the console). Nothing else: no other global, no cookie, no storage, no
style or id outside its shadow tree, no request to another host. While a block is turned, three.js listens
for the pointer on the document, as any drag does.

## Into the TREC Data Hub: "3D Maps" in the "Browse" menu

Read from the hub's public pages on 2026-12-25 (the home page, `itinerary.cgi`, `about.cgi`; `mapSearch.cgi`
and the other data pages answer with the sign-in page and could not be read): Apache 2.4.29, pages written by
`.cgi` scripts, Bootstrap 4.6.2 with jQuery 3.5.1, Font Awesome 5, OpenLayers for the maps, every library kept
on the hub itself under `/js/vendor/`; a fixed navbar of 40 px and a fixed footer of 25 px, with a map placed
between them (`top: 40px; bottom: 25px`). The steps follow from that.

1. **Copy the built folder** to the hub's web root under a name of its own, for instance `/maps3d/`
   (`rsync -a output/web/ <hub>:/.../maps3d/`). Its pages, `hub.html` and this file need not go with it;
   `block.js`, `block.css`, `vendor/`, `sites/`, `blocks/`, `samples/`, `figures/` do.
2. **One page**, for instance `maps3d.cgi`, written like the hub's other pages (its head, navbar and footer),
   with two lines of its own:

   ```html
   <!-- in the head -->
   <script type="module" src="/maps3d/block.js"></script>

   <!-- in the body, where the itinerary page has its map -->
   <trec-block style="position: absolute; left: 0; right: 0; top: 40px; bottom: 25px; overflow: auto;
                      --trec3d-height: calc(100vh - 65px);"></trec-block>
   ```

   Inside the hub's usual `<div class="container">` it works as well, without the style: the element is then
   as wide as the container and as long as its content.
3. **The menu**: in the navbar's "Browse" menu, put the line of `menu.html` below "Map search":

   ```html
   <a class='dropdown-item'    href="/mapSearch.cgi"><i class="fal fa-map-marked-alt"></i> Map search</a>
   <a class="dropdown-item" href="/maps3d.cgi"><i class="fal fa-cube"></i> 3D Maps</a>
   ```

   It is written like its neighbours (a `dropdown-item` with a light Font Awesome icon) and opens the page of
   step 2 with the list of the transects, which a reader filters by site, country or station. The address,
   the label and the icon are `hub` in `config/web.yml`; the line is written again by `make web-all` or
   `python scripts/60_web_3d.py --index`.
4. **Who may see it.** The files hold no coordinates, but a block shows where the samples were taken. On the
   hub the data pages are behind the sign-in; if the 3D maps should be too, the folder of step 1 must be
   behind it as well as the page (a static folder is not covered by a page's session check). The element
   fetches its files from its own origin with the session's cookies, so either the folder is protected by the
   server, or `base` names a script that checks the session and sends the file:
   `<trec-block base="/maps3dFile.cgi/">` asks for `/maps3dFile.cgi/sites/index.json`,
   `/maps3dFile.cgi/blocks/<id>.bin` and so on (the path after the script's name).

Things a server must get right, all true of the hub as it answered:

- `block.js` and `vendor/three/*.js` are ES modules: they must be served as JavaScript
  (`application/javascript`, as the hub serves `.js`). The element's file is named `.js`, not `.mjs`, because
  older Apache configurations have no type for `.mjs` and a browser refuses a module of another type.
- `blocks/<id>.bin` is a gzip file that the browser unpacks itself: serve it as it is, without a
  `Content-Encoding` header.
- The page and the folder on one origin (else the folder needs CORS headers).
- No `Content-Security-Policy` that forbids module scripts from the site itself (the hub sends none).

Browsers: those of 2023 on (Firefox 113, Chrome 111, Safari 16.4): WebGL 2, `DecompressionStream`, container
queries.

## The typeface

Without more, the element is set in the typeface of the page that holds it (on the hub: the hub's). For IBM
Plex Sans, the typeface of EMBL's and TREC's materials and of `block.html`, the page adds

```html
<link rel="stylesheet" href="/maps3d/fonts.css">
<trec-block style="font-family: 'IBM Plex Sans', Helvetica, Arial, sans-serif; ..."></trec-block>
```

(a typeface cannot be declared inside a shadow tree, hence the file for the page). `hub.html` does so.

## The mock-up (`hub.html`)

`make web-serve`, then `http://localhost:8000/hub.html`: the hub's navbar and footer as its home page serves
them, the item of `menu.html` in "Browse" below "Map search", and the element between navbar and footer. It loads the hub's
own Bootstrap, jQuery and stylesheets from trec.embl.de, so it needs the network (no other page here does),
and it shows no icons: the hub's icon font is not served to other sites. It is a picture of the result and a
test of the element under the hub's styles, not a page to install.

Checked on 2026-12-25 in Firefox 162, under the hub's stylesheets and, once, under its whole head as served (every
script and stylesheet of its home page): "Browse" opens with "3D Maps" below "Map search" and the item opens the
list, whose filter narrows it; a block loads, turns
by a drag, zooms by the wheel, a click selects a class; the views, the elevation band, the climb, the cut,
the profile, a class isolated, a sample chosen, the field notes; the element 720 px wide and on a window of
430 px; inside a Bootstrap container in the hub's typeface. The hub's styles change nothing inside the element
and the element's nothing outside. Not checked: the hub itself (a signed-in page, its scripts at work on a
data page), Chrome and Safari.

## Building and updating

```bash
make web-vendor          # three.js and the typeface into data/raw/web_vendor (once; the only network step)
make web-all J=6         # every block, the pages, vendor/ and menu.html into output/web (1 min)
make web T=st_abbs_lsi_1 # one block
make web-serve           # http://localhost:8000/block.html, .../hub.html
```

The versions are pinned in `config/web.yml` (`vendor.files`). The pages follow Brian Busch's
[Scent Strata](https://buschbrian.github.io/projects/scent-strata/).
