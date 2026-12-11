// Build-time asset pipeline. No Node at runtime.
//
//   node build.mjs vendor   -> refresh third-party files in core/static/core/vendor (committed)
//   node build.mjs dist     -> minify the app's JS/CSS into core/static/core/dist (Docker build)
//
import { build } from "esbuild";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const nm = (...p) => path.join(here, "node_modules", ...p);
const CORE = path.join(here, "..", "EBIL_CLAIMS", "core", "static", "core");
const VENDOR = path.join(CORE, "vendor");
const DIST = path.join(CORE, "dist");

// One SVG sprite instead of emoji. Sprite id -> lucide file name.
const ICONS = {
  "dashboard": "layout-dashboard", "layers": "layers", "car": "car", "building": "building-2",
  "shield": "shield", "scale": "scale", "chart": "chart-column", "users": "users", "settings": "settings",
  "search": "search", "bell": "bell", "help": "circle-help", "chevron-down": "chevron-down",
  "chevron-left": "chevron-left", "chevron-right": "chevron-right", "chevron-up": "chevron-up", "x": "x",
  "plus": "plus", "download": "download", "upload": "upload", "filter": "list-filter", "columns": "columns-3",
  "more": "ellipsis-vertical", "copy": "copy", "external": "external-link", "history": "history",
  "pencil": "pencil", "check": "check", "check-circle": "circle-check", "alert-triangle": "triangle-alert",
  "clock": "clock", "inbox": "inbox", "percent": "percent", "log-out": "log-out", "key": "key-round",
  "user": "user", "moon": "moon", "sun": "sun", "printer": "printer", "trash": "trash-2",
  "rotate-ccw": "rotate-ccw", "eye": "eye", "eye-off": "eye-off", "arrow-up": "arrow-up",
  "arrow-down": "arrow-down", "minus": "minus", "menu": "menu", "panel-left": "panel-left", "list": "list",
  "wifi-off": "wifi-off", "lock": "lock", "mail": "mail", "info": "info", "x-circle": "circle-x",
  "save": "save", "bookmark": "bookmark", "refresh": "refresh-cw", "spreadsheet": "file-spreadsheet",
  "shield-check": "shield-check", "arrow-right": "arrow-right", "keyboard": "keyboard",
  "trending-up": "trending-up", "trending-down": "trending-down", "rows": "rows-3", "user-plus": "user-plus",
  "user-x": "user-x", "user-check": "user-check", "calendar": "calendar", "sliders": "sliders-horizontal",
  "image": "image",
};

function sprite() {
  const symbols = Object.entries(ICONS).map(([id, file]) => {
    const svg = fs.readFileSync(nm("lucide-static", "icons", `${file}.svg`), "utf8");
    const inner = svg.replace(/<!--.*?-->/gs, "").replace(/^[\s\S]*?<svg[^>]*>/, "").replace(/<\/svg>\s*$/, "")
      .replace(/\s+/g, " ").trim();
    return `<symbol id="i-${id}" viewBox="0 0 24 24">${inner}</symbol>`;
  });
  return `<svg xmlns="http://www.w3.org/2000/svg" fill="none" stroke="currentColor" stroke-width="2" ` +
    `stroke-linecap="round" stroke-linejoin="round"><!-- Lucide icons (ISC licence) -->${symbols.join("")}</svg>\n`;
}

async function vendor() {
  fs.mkdirSync(VENDOR, { recursive: true });
  fs.mkdirSync(path.join(CORE, "fonts"), { recursive: true });
  fs.mkdirSync(path.join(CORE, "icons"), { recursive: true });

  fs.copyFileSync(nm("htmx.org", "dist", "htmx.min.js"), path.join(VENDOR, "htmx.min.js"));
  // Prefetch on hover after 65 ms (the extension's default is 100 ms).
  const preloadSrc = fs.readFileSync(nm("htmx-ext-preload", "preload.js"), "utf8");
  if (!preloadSrc.includes("const timeoutMs = 100")) throw new Error("htmx-ext-preload changed: update the hover delay patch");
  await build({ stdin: { contents: preloadSrc.replace("const timeoutMs = 100", "const timeoutMs = 65"), loader: "js" },
    outfile: path.join(VENDOR, "htmx-preload.min.js"), minify: true, bundle: false, format: "iife", target: "es2020",
    legalComments: "inline" });

  // Chart.js: only what the reports use (line + bar), tree-shaken, as a global `Chart`.
  const entry = path.join(here, "chart-entry.mjs");
  await build({ entryPoints: [entry], outfile: path.join(VENDOR, "chart.min.js"), bundle: true, minify: true,
    format: "iife", target: "es2020", legalComments: "inline", nodePaths: [nm()] });

  fs.copyFileSync(nm("@fontsource-variable", "inter", "files", "inter-latin-wght-normal.woff2"),
    path.join(CORE, "fonts", "inter-latin-wght-normal.woff2"));
  fs.writeFileSync(path.join(CORE, "icons", "sprite.svg"), sprite());
  console.log("vendor assets refreshed");
}

async function dist() {
  const jsDir = path.join(CORE, "js");
  const cssDir = path.join(CORE, "css");
  const js = fs.readdirSync(jsDir).filter((f) => f.endsWith(".js")).map((f) => path.join(jsDir, f));
  const css = fs.readdirSync(cssDir).filter((f) => f.endsWith(".css")).map((f) => path.join(cssDir, f));
  fs.rmSync(DIST, { recursive: true, force: true });
  await build({ entryPoints: js, outdir: path.join(DIST, "js"), minify: true, bundle: false, target: "es2020",
    legalComments: "none" });
  await build({ entryPoints: css, outdir: path.join(DIST, "css"), minify: true, bundle: false });
  // dist/css is one level deeper than css/: fix relative asset URLs (fonts, icons).
  for (const file of fs.readdirSync(path.join(DIST, "css"))) {
    const p = path.join(DIST, "css", file);
    fs.writeFileSync(p, fs.readFileSync(p, "utf8").replace(/url\((["']?)\.\.\/(fonts|icons|vendor)\//g, "url($1../../$2/"));
  }
  console.log(`minified ${js.length} JS and ${css.length} CSS files into core/static/core/dist`);
}

const mode = process.argv[2];
if (mode === "vendor") await vendor();
else if (mode === "dist") await dist();
else { console.error("usage: node build.mjs vendor|dist"); process.exit(1); }
