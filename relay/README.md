# The Nasby push relay

Apple only accepts a notification signed with the app maker's key. That key can't be in public code or on everybody's NAS, so it
lives here, in one small Cloudflare Worker at `push.nasby.app`. A NAS asks the relay, the relay asks Apple.

## What it is given

- The Apple address of one iPhone or iPad (a long code; it names no person).
- The message, **encrypted** with a key that only that device and its NAS have. The relay can't read it.
- Whether the device is a test build, and whether the message is urgent.
- As with any web request, Cloudflare sees the internet address the NAS calls from.

## What it isn't given

File names, folder names, accounts, passwords, or the key to the message. It writes nothing down and keeps no log of what it gets.
To stop floods it counts, in memory only, how often each internet address has sent and each device's code has been sent to.
A count is forgotten with the first request after its minute is over, or when Cloudflare drops that copy of the Worker.
Apple receives the device's code, the words "Nasby / Something new on your NAS", and the encrypted message.

## Limits

- One internet address (for IPv6, one /64, which is one household) may send 120 messages a minute.
- One device may be sent 20 messages a minute.

More than that is answered with status 429 and a sentence, and Apple isn't asked. The NAS shows it as that device not
getting the message.

The Worker counts this itself, so it also works when pasted into the dashboard. Each running copy of the Worker counts on
its own, so the real number can be higher. A deploy with Wrangler (4.36.0 or newer) also sets up Cloudflare's own rate
limit counters from `wrangler.toml`, which count across the copies in one Cloudflare location, approximately.

## What it doesn't stop

It asks nobody who they are. Someone who has a device's code could make that device show "Something new on your NAS", up to
the limits above, over and over. They could not put their own words there.

The free plan answers 100,000 requests a day (counted from midnight UTC), then shows error 1027 and no notification gets
through. A refusal by the Worker still uses up one of them. The rule below stops the fastest floods, but someone who stays
just under it, or comes from many addresses, can still use up the day.

## Putting it on Cloudflare

You need the `nasby.app` domain in your Cloudflare account, and from Apple's developer site an APNs key: the `.p8` file, its
Key ID and your Team ID.

When you make the key, press **Configure** beside "Apple Push Notifications service (APNs)" and choose the environment
**Sandbox & Production**. Apple's own choice is Sandbox, which a build from TestFlight or the App Store can't use: Apple then
answers `BadEnvironmentKeyInToken`. The environment of a key can't be changed later, only a new key made.

1. In Cloudflare's dashboard open **Workers & Pages**, then **Create**, and start from **Hello World**. Name it `nasby-push` and
   press **Deploy**.
2. Press **Edit code**, delete what is there, paste all of `worker.js`, and press **Deploy**.
3. In the Worker's **Settings**, under **Variables and Secrets**, add three entries of type **Secret**:
   - `APNS_KEY`: the whole text of the `.p8` file, with its first and last lines
   - `APNS_KEY_ID`: the Key ID
   - `APNS_TEAM_ID`: the Team ID
4. In **Settings**, under **Domains & Routes**, add a **Custom domain**: `push.nasby.app`. Turn the `workers.dev` address off.
5. In **Settings**, under **Observability**, make sure logs are off.
6. Add the one rate limiting rule the free plan has, which is meant to turn a flood away before it reaches the Worker. Open
   the `nasby.app` domain, then **Security rules**, **Create rule**, **Rate limiting rules**, and set:
   - **Rule name**: `Relay flood`
   - **Field** `URI Path`, **Operator** `equals`, **Value** `/v1/send`
   - **With the same characteristics**: IP
   - **When rate exceeds**: 50 requests per 10 seconds
   - **Choose action**: *Block*, **Duration**: 10 seconds

   Then press **Deploy**.

Never put the key or the two IDs into a file in this repository.

To see that it answers, paste this into a terminal. It should print `The request is not a JSON object.`, or, if one of the three
secrets is missing, a sentence saying the relay is not set up.

```bash
curl -X POST https://push.nasby.app/v1/send -d '[]'
```

## Not verified

- That Cloudflare reaches Apple over HTTP/2, which Apple demands. It shows at the first real notification.
- The relay has only been tried with a stand-in for Apple, never on Cloudflare. Neither have the limits.
- That what the rate limiting rule blocks doesn't count against the 100,000 a day: Cloudflare's documentation doesn't say.
- That the `wrangler.toml` counters work on the free plan: the documentation doesn't name the plan.
- The names of the dashboard's buttons are from memory and Cloudflare moves them now and then.

## Checking the code

`node relay/test.mjs` (Node 20 or newer).
