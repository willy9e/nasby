// The steps for a public way in, each with a small drawing of where to press. Drawn here and not photographed: a screenshot shows
// somebody's account and is wrong as soon as a button moves. They're in two stages, so only what's needed now is on the page.
import { esc } from "@core/dom";
import { box, entry, open, picture, plain, press } from "@core/sketch";

export type Guided = "cloudflare" | "pangolin";

/** What Cloudflare and Pangolin call things on their own pages. Only here, so a renamed button is one change. Cloudflare's as seen there on 27 Dec 2026 */
export const CF = { networking: "Networking", tunnels: "Tunnels", create: "Create Tunnel", docker: "Docker", routes: "Routes", addRoute: "Add route", published: "Published application", sub: "Subdomain", domain: "Domain", path: "Path", serviceURL: "Service URL",
  page: "https://dash.cloudflare.com/?to=/:account/tunnels" };
const PG = { site: "Add Site", docker: "Docker", resource: "Add Resource", target: "Target" };

export const LINKS_ADDRESS = "http://web:8090";

const copy = (v: string) => `<button type="button" class="sm" data-act="copyText" data-v="${esc(v)}">Copy</button>`;

const STEPS: Record<Guided, Record<"connect" | "route", () => string>> = {
  cloudflare: {
    connect: () => `<p class="small">You need a free Cloudflare account and a domain that's on it.</p><ol class="small">
      <li>Open <b>${open(CF.page, `${CF.networking} → ${CF.tunnels}`)}</b> at Cloudflare, press <b>${CF.create}</b> and name it <code>nasby</code>.
        ${picture(`Under ${CF.networking}, open ${CF.tunnels}, then press ${CF.create} at the top right.`,
          `<span style="display:flex;gap:6px;align-items:start"><span style="display:grid;gap:4px">${plain(CF.networking)}${box(CF.tunnels)}</span><span style="margin-left:auto">${press(`+ ${CF.create}`)}</span></span>`)}</li>
      <li>Choose <b>${CF.docker}</b> and copy the command. Don't run it: paste it here and Nasby does the rest.
        ${picture(`Choose ${CF.docker}, then copy the command it shows.`, press(CF.docker), box("docker run … --token …"))}</li></ol>`,
    route: () => `<ol class="small" start="3">
      <li>Under <b>${open(CF.page, `${CF.networking} → ${CF.tunnels}`)}</b>, click your tunnel's name. On its page open the <b>${CF.routes}</b> tab, press <b>${CF.addRoute}</b> and choose <b>${CF.published}</b>.
        Not the ${CF.routes} in the menu on the left: those are for private networks.
        ${picture(`On the tunnel's own page, open the ${CF.routes} tab, press ${CF.addRoute} at the top right, then choose ${CF.published}.`,
          `<span style="display:flex;gap:6px;align-items:center;flex-wrap:wrap">${plain("Overview")}${box(CF.routes)}${plain("Live logs")}<span style="margin-left:auto">${press(`+ ${CF.addRoute}`)}</span></span>`, box(CF.published))}</li>
      <li>In <b>${CF.sub}</b> type a name such as <code>share</code>, choose your <b>${CF.domain}</b> and leave <b>${CF.path}</b> empty. In <b>${CF.serviceURL}</b> paste <code>${LINKS_ADDRESS}</code> ${copy(LINKS_ADDRESS)}, then press <b>${CF.addRoute}</b>.
        ${picture(`${CF.sub} share, your ${CF.domain}, ${CF.path} empty, ${CF.serviceURL} ${LINKS_ADDRESS}, then press ${CF.addRoute}.`, entry(CF.sub, "share"), entry(CF.domain, "example.com"), entry(CF.path, "\u00a0"), entry(CF.serviceURL, LINKS_ADDRESS, true), press(CF.addRoute))}</li></ol>
      <p class="small">Nasby notices by itself and tests it.</p>`,
  },
  pangolin: {
    connect: () => `<ol class="small">
      <li>In Pangolin, press <b>${PG.site}</b> and choose <b>${PG.docker}</b>.
        ${picture(`In Pangolin, press ${PG.site} and choose ${PG.docker}.`, press(PG.site), box(PG.docker))}</li>
      <li>Copy the command it shows and paste it here, or fill in the three parts.
        ${picture("Copy the command Pangolin shows.", box("docker run … --id … --secret …"), press("Copy"))}</li></ol>`,
    route: () => `<ol class="small" start="3">
      <li>In Pangolin, press <b>${PG.resource}</b> and pick this site. Set the <b>${PG.target}</b> to <code>http</code>, <code>web</code>, port <code>8090</code>.
        ${picture(`Press ${PG.resource}. ${PG.target}: http, web, port 8090.`, press(PG.resource), entry("Method", "http"), entry("Address", "web"), entry("Port", "8090", true))}</li>
      <li>Pangolin puts its own sign-in in front of each address. Turn that off for this one: only shared links open here.
        ${picture("Turn Pangolin's sign-in off for this address.", entry("Sign-in", "Off", true))}</li></ol>`,
  },
};

export const steps = (kind: Guided, stage: "connect" | "route"): string => STEPS[kind][stage]();
