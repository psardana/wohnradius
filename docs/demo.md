# The demo site

`wohnradius demo` writes a static copy of the page to `site/`. It holds only the example workplaces from `cities/*.json`. Workplaces you added, pinned listings and your own prices are left out.

```bash
wohnradius examples munich      # and berlin, hamburg, stuttgart
wohnradius demo
wohnradius serve --folder site
```

## Publishing it on GitHub Pages

The site is built on your computer, because computing it needs several GB of routing data, and pushed to a branch of its own:

```bash
tools_dir=$(mktemp -d) && cp -R site/. "$tools_dir" && cd "$tools_dir" && git init -b gh-pages && git add -A && git commit -m "Update demo" && git push --force https://github.com/psardana/wohnradius.git gh-pages
```

Then choose the branch `gh-pages` under Settings → Pages. GitHub refuses files over 100 MB; the base maps are well below that at the zoom level used here.

A demo ages: it shows the travel day it was computed for. Rebuild it when the timetable changes, in mid-December and mid-June.
