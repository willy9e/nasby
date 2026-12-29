// The pieces a setup guide's drawings are made of, in the page's own colors so they follow light and dark. Used by the guide for
// sending email through Cloudflare (mail-guide.ts) and, as "@core/sketch", by the Remote access add-on's guide.
import { esc } from "./dom";

const BOX = "border:1px solid var(--line);border-radius:var(--r-s);padding:4px 9px;background:var(--card);overflow-wrap:anywhere";
const MARK = ";border:2px solid var(--fill);font-weight:600";
export const press = (t: string) => `<span style="justify-self:start;border-radius:var(--r-pill);padding:4px 12px;font-weight:600;background:var(--fill);color:var(--accent-ink)">${esc(t)}</span>`;
export const plain = (t: string, indent = 0) => `<span style="color:var(--muted);padding-left:${indent}px">${esc(t)}</span>`;
export const box = (t: string, mark = false) => `<span style="${BOX}${mark ? MARK : ""}">${esc(t)}</span>`;
export const entry = (label: string, value: string, mark = false) => `<span style="display:grid;grid-template-columns:84px minmax(0,1fr);gap:6px;align-items:center">${plain(label)}<span style="${BOX}${mark ? MARK : ""}">${esc(value)}</span></span>`;
export const picture = (alt: string, ...parts: string[]) => `<div role="img" aria-label="${esc(alt)}" style="display:grid;gap:6px;max-width:300px;margin:8px 0 14px;padding:10px;border:1px solid var(--line);border-radius:var(--r-m);background:var(--field);font-size:var(--t-s);color:var(--ink)">${parts.join("")}</div>`;
export const open = (href: string, text: string) => `<a href="${esc(href)}" target="_blank" rel="noopener">${esc(text)}</a>`;
