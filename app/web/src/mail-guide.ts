// How to set up Cloudflare for sending email, on the card for password reset by email (security.ts). Drawn, as the Remote access
// guide is (addons/remote/web/guide.ts), and in the same pieces.
import { box, entry, open, picture, plain, press } from "./sketch";

/** What Cloudflare calls things on its own pages. Only here, so a renamed button is one change. The Connect to Email Service page
 *  and its button were seen on 28 Dec 2026: connect, workers, rest, smtp, createSending, and the permission's sending and edit.
 *  The others are from Cloudflare's documentation, December 2026, and not yet compared with its pages */
export const CF = { compute: "Compute", service: "Email Service", sending: "Email Sending", onboard: "Onboard Domain", done: "Done", domain: "Domain",
  routing: "Email Routing", destinations: "Destination Addresses", verified: "Verified",
  connect: "Connect to Email Service", workers: "Workers", rest: "REST API", smtp: "SMTP", createSending: "Create Email Sending token", tokens: "Account API Tokens", edit: "Edit",
  home: "https://dash.cloudflare.com/", tokenPage: "https://dash.cloudflare.com/?to=/:account/api-tokens" };

export const mailSteps = (): string => `<ol class="small">
  <li>Open <b>${open(CF.home, `${CF.compute} → ${CF.service} → ${CF.sending}`)}</b> at Cloudflare. Press <b>${CF.onboard}</b>, choose your domain and press <b>${CF.done}</b>. Cloudflare adds the DNS records itself.
    Not <b>${CF.routing}</b>: that one is for receiving email. If your domain already gets email somewhere else, don't activate it.
    ${picture(`Under ${CF.compute}, then ${CF.service}, open ${CF.sending}. Press ${CF.onboard} and choose your domain.`,
      `<span style="display:grid;gap:4px;justify-items:start">${plain(CF.compute)}${plain(CF.service, 10)}<span style="display:grid;margin-left:20px">${box(CF.sending, true)}</span></span>`, press(CF.onboard), entry(CF.domain, "example.com"))}</li>
  <li>Under <b>${CF.service} → ${CF.routing} → ${CF.destinations}</b>, add the address your emails go to, then press the link in the email Cloudflare sends you. You only need the address there, no routing rules.
    ${picture(`In ${CF.destinations}, you@example.com shows as ${CF.verified}.`, plain(CF.destinations),
      `<span style="display:flex;gap:6px;align-items:center;flex-wrap:wrap">${box("you@example.com")}${box(`✓ ${CF.verified}`, true)}</span>`)}</li>
  <li>On Cloudflare's <b>${CF.connect}</b> page, open the <b>${CF.rest}</b> tab, press <b>${CF.createSending}</b> and copy the token. Cloudflare shows it only once.
    No such button? Make a custom token with the permission <b>${CF.sending}: ${CF.edit}</b> under <b>${open(CF.tokenPage, CF.tokens)}</b>.
    ${picture(`On the ${CF.connect} page, open the ${CF.rest} tab and press ${CF.createSending}.`, `<b>${CF.connect}</b>`,
      `<span style="display:flex;gap:6px;align-items:center;flex-wrap:wrap">${plain(CF.workers)}${box(CF.rest, true)}${plain(CF.smtp)}</span>`, press(CF.createSending))}</li>
  <li>Paste the token below, type the address to send from, like <code>nasby@yourdomain.com</code>, and press <b>Save</b>. Then send yourself a test: open <a href="#/settings/alerts">Alerts</a> under Notifications in Settings, type your address in <b>Email address</b> and press <b>Send a test</b>.
    ${picture("Paste the token into API token, fill in Send from, then press Save.", entry("API token", "••••••••", true), entry("Send from", "nasby@example.com"), press("Save"))}</li></ol>
  <p class="small">${open("https://developers.cloudflare.com/email-service/api/send-emails/smtp/", "Cloudflare's guide")}</p>`;
