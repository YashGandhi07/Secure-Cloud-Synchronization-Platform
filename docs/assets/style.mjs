// Shared look of the generated images: one card, one font, one set of colours. Needs Chrome and: npm install --no-save playwright mermaid
import { chromium } from "playwright";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

export const ink = "#191919", soft = "#5f5f5f", line = "#e3e3e3", blue = "#257de0", orange = "#c2571a", gray = "#9c9c9c", red = "#c22b2c", green = "#006c10";
const css = `*{box-sizing:border-box} body{margin:0;background:#fff;color:${ink};font:16px/1.45 -apple-system,"Segoe UI",Roboto,sans-serif}
  #card{width:1200px;padding:32px 36px;background:#fff;border:1px solid ${line};border-radius:12px} h1{font-size:24px;font-weight:650;margin:0 0 4px} p{margin:0 0 20px;color:${soft}}
  p.source{margin:18px 0 0;font-size:13px} svg{display:block;max-width:100%;margin:auto} text{font-family:inherit}`;

export const open = () => chromium.launch({ channel: "chrome" });
export async function card(browser, file, { title, sub, body, source = "", mermaid }) {
  const page = await browser.newPage({ viewport: { width: 1300, height: 900 }, deviceScaleFactor: 2 });
  await page.setContent(`<style>${css}</style><div id="card"><h1>${title}</h1><p>${sub}</p><div id="body">${body ?? ""}</div>${source && `<p class="source">${source}</p>`}</div>`);
  if (mermaid) {
    await page.addScriptTag({ path: createRequire(import.meta.url).resolve("mermaid/dist/mermaid.min.js") });
    await page.evaluate(async ([code, c]) => {
      mermaid.initialize({ startOnLoad: false, theme: "base", flowchart: { useMaxWidth: true, curve: "basis", padding: 14, wrappingWidth: 420, rankSpacing: 38, nodeSpacing: 40 }, sequence: { useMaxWidth: true, mirrorActors: false }, er: { useMaxWidth: true },
        themeVariables: { fontFamily: getComputedStyle(document.body).fontFamily, fontSize: "16px", primaryColor: "#eef5fd", primaryBorderColor: c.blue, primaryTextColor: c.ink, lineColor: c.soft, clusterBkg: "#fafafa",
          clusterBorder: "#c2c2c2", edgeLabelBackground: "#ffffff", actorBkg: "#eef5fd", actorBorder: c.blue, signalColor: c.soft, noteBkgColor: "#fff6e5", noteBorderColor: "#d9a440", attributeBackgroundColorOdd: "#fff", attributeBackgroundColorEven: "#f6f6f6" } });
      document.getElementById("body").innerHTML = (await mermaid.render("d", code)).svg;
    }, [readFileSync(mermaid, "utf8"), { blue, ink, soft }]);
  }
  await page.locator("#card").screenshot({ path: file, omitBackground: true });
  await page.close();
}

// Horizontal bars: rows of {label, value, text, color, low, high}; low and high draw the range of the rounds.
export function bars(rows, { width = 1126, label = 330, max = Math.max(...rows.map(r => r.high ?? r.value)), row = 46 } = {}) {
  const w = width - label - 190, x = v => label + v / max * w;
  return `<svg viewBox="0 0 ${width} ${rows.length * row + 4}" width="${width}">` + rows.map((r, i) => {
    const y = i * row + 8, h = 24, end = x(r.value);
    return `<text x="${label - 14}" y="${y + 17}" text-anchor="end" font-size="16" fill="${ink}">${r.label}</text>` +
      (r.value ? `<path d="M${label} ${y}h${Math.max(end - label - 4, 0)}q4 0 4 4v${h - 8}q0 4 -4 4H${label}z" fill="${r.color}"/>` : "") +
      (r.low ? `<path d="M${x(r.low)} ${y + 12}H${x(r.high)}M${x(r.low)} ${y + 6}v12M${x(r.high)} ${y + 6}v12" stroke="${ink}" stroke-width="1.5" fill="none"/>` : "") +
      `<text x="${Math.max(end, r.high ? x(r.high) : 0) + 10}" y="${y + 17}" font-size="16" font-weight="600" fill="${ink}">${r.text}</text>`;
  }).join("") + `<path d="M${label} 0V${rows.length * row}" stroke="#c2c2c2"/></svg>`;
}
