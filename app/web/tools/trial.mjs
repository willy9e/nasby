// Builds app.js with one of its pages drawn by a component of the tests' own, so that parts which no page uses yet can be tried in a browser:
//   node tools/trial.mjs <route> <component> <app.js to write>        (tests/browser/trial.py)
// The component has its `load` beside it, in its <script module>, and imports the page's modules as "@core/<path>"
import * as esbuild from "esbuild";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { compile, compileModule } from "svelte/compiler";

const web = path.dirname(path.dirname(fileURLToPath(import.meta.url))), [route, component, outfile] = process.argv.slice(2);
const read = p => fs.promises.readFile(p, "utf8");
const trial = {
  name: "trial",
  setup(b) {
    b.onLoad({ filter: /\.svelte$/ }, async a => ({ loader: "js", contents: compile(await read(a.path), { filename: path.basename(a.path), runes: true }).js.code }));
    b.onLoad({ filter: /\.svelte\.ts$/ }, async a => ({ loader: "js",
      contents: compileModule((await esbuild.transform(await read(a.path), { loader: "ts" })).code, { filename: path.basename(a.path) }).js.code }));
    b.onLoad({ filter: /\/src\/router\.ts$/ }, async a => {
      const was = await read(a.path), now = was.replace(new RegExp(`\\b${route}: \\w+([,(])`), `${route}: sveltePage("${route}", Trial, loadTrial)$1`);
      if (now === was) throw new Error(`router.ts has no page "${route}" that's drawn by a function`);
      return { loader: "ts", contents: `import Trial, { load as loadTrial } from ${JSON.stringify(path.resolve(component))};\n${now}` };
    });
    const fromWeb = (filter, name) => b.onResolve({ filter }, a => a.resolveDir === web ? null : b.resolve(name(a.path), { resolveDir: web, kind: a.kind }));
    fromWeb(/^svelte(\/|$)/, n => n);
    fromWeb(/^@core\//, n => `./src/${n.slice(6)}`);
  },
};
await esbuild.build({ entryPoints: [path.join(web, "src/main.ts")], outfile, bundle: true, format: "iife", target: ["es2020", "safari15"], minify: true,
  conditions: ["svelte", "module", "production"], plugins: [trial], legalComments: "none", logLevel: "error", charset: "utf8" });
