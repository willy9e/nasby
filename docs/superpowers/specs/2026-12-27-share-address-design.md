# Shared links on a public address of their own

Approved by the owner on 27 Dec 2026: "Only shared files", and a Cloudflare guide that is short, exact and has pictures.

## Why

A link somebody is sent opens only when they can reach its address. OneNAS has one address for everything (alerts, shared
links, phones, the calendar), and without one it uses whatever address the owner has open: often Tailscale's, which nobody
else can open. The people links are for aren't on the owner's Tailscale.

## Goals

1. Shared links and "Get files" links use a public address when there is one. Alerts, phones and the calendar keep theirs.
2. The public address opens shared links and upload pages, and nothing else: no sign-in page, no API.
3. OneNAS tries the public address for real and says in plain words what is in the way.
4. The Share box says before a link is made who can open it, and leads to setting up a public address.
5. The guides for Cloudflare and Pangolin match what their pages say today, with drawn pictures.

Not goals: Tailscale Funnel; forcing a public address (a Tailscale link is right for family); making tunnels through
Cloudflare's API; changing who may share.

Would make it a failure: somebody's only way in from outside closing with an update; the whole of OneNAS open to the
internet while the page says only shared links are.

## Approaches

- **A second port that only serves shared links (chosen).** The web container also listens on 8090. A request that came in
  there gets shared links and upload pages, and "not found" for all else. Tunnels point at `web:8090`. Which port a
  connection came in on can't be faked or go stale. Cost: whoever has a tunnel to `web:8080` changes one field there.
- **Telling by the tunnel's container.** One click in OneNAS and nothing to change at Cloudflare, but a container gets a new
  address when it's made again, and until OneNAS notices, everything would be open. Wrong way to fail.
- **Telling by the host name asked for.** For Pangolin OneNAS doesn't know the name unless it's typed in.

## How it behaves

**The door.** On 8090: `/s/…`, `/u/…` and the one script the upload page needs. Anything else, `/` too, is a plain 404 page
that doesn't say what OneNAS is. The port isn't published on the NAS; only containers beside it reach it.

**Which address a link gets**, first that applies: the one typed in Settings → Sharing; the public way that is on and has an
address (the owner's pick when there are two); then as today. Stored links get the new address too, since it is put together
when they're shown. Links already sent keep working where they did.

**The test.** OneNAS makes a one-time code, asks for it through the public address, and says one of: works, only shared
links; works, but opens all of OneNAS (and the field to change); a sign-in page is in the way (and the rule to add); reaches
something else; can't be reached. Run when a way first gets its address, daily, and by a button.

**Who is on 8080 already** stays on, unchanged. The card says "Opens all of OneNAS" and shows the one field to change. When
it has changed and alerts used that address, they go back to the address before it, or Tailscale's.

**Two-step sign-in** stays required for public ways: a wrong digit at Cloudflare would open everything.

**The Share box** says "Anyone with the link can open it" or "Only people on your Tailscale or home network can open it" with
"Set up a public address" (for others: "ask the owner"). The link can be made either way.

**The guide.** Numbered steps, each with one small picture drawn in the page's own style, not a screenshot: a real one shows
somebody's account and is wrong as soon as Cloudflare moves a button. Exact words in bold, values with a Copy button, a link
straight to the right page.
