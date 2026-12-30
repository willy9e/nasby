#!/usr/bin/env python3
"""The web app's menu icons, as template pictures for the Mac's sidebar: run after they change in the web app.
Writes ios/NasbyMac/WebIcons.xcassets from app/web/src/dom.ts and the add-ons' own."""
import glob
import json
import os
import re
import shutil

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, "ios", "NasbyMac", "WebIcons.xcassets")


def icons() -> dict[str, str]:
    with open(os.path.join(ROOT, "app", "web", "src", "dom.ts")) as f:
        source = f.read()
    block = source[source.index("export const ICONS"):]
    block = block[:block.index("\n};")]
    found = dict(re.findall(r"(\w+): '([^']*)'", block))
    for path in glob.glob(os.path.join(ROOT, "addons", "*", "web", "*.ts")):
        with open(path) as f:
            for one in re.findall(r"icons: \{([^\n]*)\}", f.read()):
                found.update(re.findall(r"(\w+): '([^']*)'", one))
    return found


def main() -> None:
    shutil.rmtree(OUT, ignore_errors=True)
    os.makedirs(OUT)
    info = {"author": "xcode", "version": 1}
    with open(os.path.join(OUT, "Contents.json"), "w") as f:
        json.dump({"info": info}, f, indent=2)
    for name, shapes in sorted(icons().items()):
        folder = os.path.join(OUT, f"web-{name}.imageset")
        os.makedirs(folder)
        with open(os.path.join(folder, f"{name}.svg"), "w") as f:
            f.write('<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#000000" '
                    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">' + shapes.replace("currentColor", "#000000") + "</svg>\n")
        with open(os.path.join(folder, "Contents.json"), "w") as f:
            json.dump({"images": [{"filename": f"{name}.svg", "idiom": "universal"}], "info": info,
                       "properties": {"preserves-vector-representation": True, "template-rendering-intent": "template"}}, f, indent=2)


if __name__ == "__main__":
    main()
