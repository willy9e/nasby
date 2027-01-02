// Draws a component to HTML without a browser, for the tests (tests/web_render.py): node tools/render.mjs <file.svelte> [who is signed in] < {"some": "props"}
// The compiler is the page's, told to write for a server. So nothing runs that needs a screen: no clicks, no effects, no timers.
import * as esbuild from "esbuild";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { compile, compileModule } from "svelte/compiler";

const web = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const file = path.resolve(process.argv[2]), props = JSON.parse(fs.readFileSync(0, "utf8") || "{}"), me = process.argv[3];
const read = p => fs.promises.readFile(p, "utf8");
const forServer = {
  name: "for-server",
  setup(b) {
    b.onLoad({ filter: /\.svelte$/ }, async a => ({ loader: "js", contents: compile(await read(a.path), { filename: a.path, generate: "server", runes: true }).js.code }));
    b.onLoad({ filter: /\.svelte\.ts$/ }, async a => ({ loader: "js",      // the compiler reads no types in a module, so esbuild takes them out first
      contents: compileModule((await esbuild.transform(await read(a.path), { loader: "ts" })).code, { filename: a.path, generate: "server" }).js.code }));
    // Svelte and the page's modules are found from here, wherever the component lies: an add-on's, or a test's own
    const fromWeb = (filter, name) => b.onResolve({ filter }, a => a.resolveDir === web ? null : b.resolve(name(a.path), { resolveDir: web, kind: a.kind }));
    fromWeb(/^svelte(\/|$)/, n => n);
    fromWeb(/^@core\//, n => `./src/${n.slice(6)}`);
  },
};
const { outputFiles: [made] } = await esbuild.build({
  stdin: { contents: `export { default as what } from ${JSON.stringify(file)}; export { render } from "svelte/server";${me ? ' export { setMe } from "./src/state";' : ""}`, resolveDir: web },
  bundle: true, write: false, format: "esm", platform: "node", conditions: ["svelte", "production"], plugins: [forServer], logLevel: "error",
});

// The page's modules look at it as they load (state.ts, dom.ts): enough of one that they can
const nothing = () => new Proxy(function () {}, { get: (_, k) => k === Symbol.toPrimitive ? () => "" : k === "then" ? undefined : nothing(), apply: nothing, construct: nothing, set: () => true });
for (const k of ["document", "location", "window", "matchMedia", "MutationObserver", "IntersectionObserver", "ResizeObserver", "HTMLElement", "customElements", "addEventListener"]) globalThis[k] ??= nothing();
const empty = { length: 0, key: () => null, getItem: () => null, setItem() {}, removeItem() {} };
for (const k of ["localStorage", "sessionStorage"]) Object.defineProperty(globalThis, k, { value: empty, configurable: true });
globalThis.fetch = async what => { throw new Error(`${what} was asked for while drawing. Give the component its data as props`); };

const folder = fs.mkdtempSync(path.join(os.tmpdir(), "nasby-render-")), page = path.join(folder, "page.mjs");      // a file, so that an error names a line
fs.writeFileSync(page, made.text);
const { what, render, setMe } = await import(pathToFileURL(page)).finally(() => fs.rmSync(folder, { recursive: true }));
if (me) setMe(JSON.parse(me));
fs.writeSync(1, (await render(what, { props })).body);
process.exit(0);          // a module may have started a timer
