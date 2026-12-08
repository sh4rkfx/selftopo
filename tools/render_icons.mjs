// Renders the PNG icons of the dashboard from the SVG files that tools/logo.py writes.
//
//   python tools/logo.py && node tools/render_icons.mjs
//
// Needs Node.js with Playwright and its Chromium (`npm i -g playwright && npx playwright install chromium`).

import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const ICONS = join(dirname(fileURLToPath(import.meta.url)), "..", "dashboard", "icons");

// PNG file, its edge length in pixels and the SVG it is rendered from
const TARGETS = [
  ["icon-512.png", 512, "icon.svg"],
  ["icon-192.png", 192, "icon.svg"],
  ["favicon-32.png", 32, "icon.svg"],
  ["maskable-512.png", 512, "maskable.svg"],
  ["apple-touch-icon.png", 180, "maskable.svg"],
];

const browser = await chromium.launch();
for (const [png, size, svg] of TARGETS) {
  const page = await browser.newPage({ viewport: { width: size, height: size }, deviceScaleFactor: 1 });
  const data = readFileSync(join(ICONS, svg)).toString("base64");
  await page.setContent(
    `<html><body style="margin:0;background:transparent">` +
      `<img src="data:image/svg+xml;base64,${data}" width="${size}" height="${size}" style="display:block"></body></html>`,
  );
  await page.locator("img").evaluate((img) => img.decode());
  await page.screenshot({ path: join(ICONS, png), omitBackground: true });
  await page.close();
  console.log(`wrote dashboard/icons/${png}`);
}
await browser.close();
