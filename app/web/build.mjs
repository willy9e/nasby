// Builds Nasby's browser code: src/main.ts → app/nasby/static/app.js (from app/web), src/login.ts → login.js.
// One bundle each, minified (the .js.map next to it maps back to the .ts); the plug-in below compiles Svelte. `--watch` rebuilds on save.
import * as esbuild from "esbuild";
import fs from "node:fs";
import path from "node:path";
import remap from "@jridgewell/remapping";
import { compile, compileModule } from "svelte/compiler";

// Svelte components (*.svelte) and plain modules with runes (*.svelte.ts). The compiler is given the name relative to
// app/web: what comes out must be the same on every machine, or the add-ons' web.js would differ from the repo's.
const svelte = {
  name: "nasby-svelte",
  setup(b) {
    const at = (w, file) => ({ file, line: w.start?.line ?? 1, column: w.start?.column ?? 0 });
    const on = (filter, make) => b.onLoad({ filter }, async a => {
      const file = path.relative(process.cwd(), a.path).replaceAll("\\", "/"), watchFiles = [a.path];
      try {
        const { js, warnings } = await make(await fs.promises.readFile(a.path, "utf8"), file, path.basename(a.path));
        const map = Buffer.from(js.map.toString()).toString("base64");
        return { contents: `${js.code}\n//# sourceMappingURL=data:application/json;base64,${map}`, loader: "js", watchFiles,
          warnings: warnings.map(w => ({ text: w.message, location: at(w, file) })) };
      } catch (e) { return { errors: [{ text: e.message, location: at(e, file) }], watchFiles }; }
    });
    on(/\.svelte$/, (source, filename) => {
      const r = compile(source, { filename, runes: true, css: "external", modernAst: true });
      // Asked of the source, not of the css that came out: <svelte:options css="injected"> puts none out
      if (r.ast.css) throw new Error("A component has no <style>: its rules go in app/nasby/static/app.css");
      return r;
    });
    on(/\.svelte\.ts$/, async (source, filename, base) => {   // the compiler reads no types in a module: esbuild takes them out first
      const ts = await b.esbuild.transform(source, { loader: "ts", sourcemap: true, sourcefile: base,
        tsconfigRaw: { compilerOptions: { verbatimModuleSyntax: true } } });
      const r = compileModule(ts.code, { filename });
      return { warnings: r.warnings, js: { code: r.js.code, map: remap([r.js.map, ts.map], () => null) } };
    });
  },
};

const out = "../nasby/static";
const opts = {
  entryPoints: { app: "src/main.ts", login: "src/login.ts", theme: "src/theme-early.ts" },
  outdir: out,
  bundle: true,
  format: "iife",
  target: ["es2020", "safari15"],
  sourcemap: "linked",
  minify: true,                      // the browser gets the small copy; the .map file points back to the .ts
  conditions: ["svelte", "module", "production"],   // which of a package's files: svelte's own, without its checks for developers
  plugins: [svelte],
  legalComments: "none",
  logLevel: "info",
  charset: "utf8",
  banner: { js: "/* Nasby: built from app/web/src by esbuild. Edit the .ts files, not this. */" },
};
// Add-ons (../../addons/<id>/web/index.ts → ../../addons/<id>/web.js). Their imports of
// "@core/<module>" read the running page's modules (window.Nasby.mods, set in main.ts) instead of
// bundling copies, so an add-on shares the page's state, menu and buttons.
const core = {
  name: "nasby-core",
  setup(b) {
    b.onResolve({ filter: /^@core\// }, a => ({ path: a.path.slice(6), namespace: "core" }));
    b.onLoad({ filter: /.*/, namespace: "core" }, a => ({ contents: `module.exports = window.Nasby.mods[${JSON.stringify(a.path)}];`, loader: "js" }));
  },
};
const addonsRoot = "../../addons";
const addons = fs.existsSync(addonsRoot) ? fs.readdirSync(addonsRoot).filter(d => fs.existsSync(`${addonsRoot}/${d}/web/index.ts`)) : [];
const addonOpts = addons.map(id => ({
  ...opts, entryPoints: [`${addonsRoot}/${id}/web/index.ts`], outdir: undefined, outfile: `${addonsRoot}/${id}/web.js`,
  sourcemap: false, plugins: [core],
  banner: { js: `/* Nasby add-on "${id}": built from addons/${id}/web by esbuild (app/web/build.mjs). Edit the .ts files, not this. */` },
}));

if (process.argv.includes("--watch")) {
  for (const o of [opts, ...addonOpts]) await (await esbuild.context(o)).watch();
} else {
  for (const o of [opts, ...addonOpts]) await esbuild.build(o);
}
