# The Nasby push relay

Apple only accepts a notification signed with the app maker's key. That key can't be in public code or on everybody's NAS, so it
lives here, in one small Cloudflare Worker at `push.nasby.app`. A NAS asks the relay, the relay asks Apple.

## What it is given

- The Apple address of one iPhone or iPad (a long code; it names no person).
- The message, **encrypted** with a key that only that device and its NAS have. The relay can't read it.
- Whether the device is a test build, and whether the message is urgent.
- As with any web request, Cloudflare sees the internet address the NAS calls from.

## What it isn't given

File names, folder names, accounts, passwords, or the key to the message. It stores nothing and writes no log of what it gets.
Apple receives the device's code, the words "Nasby / Something new on your NAS", and the encrypted message.

## What it doesn't stop

It asks nobody who they are. Someone who has a device's code could make that device show "Something new on your NAS".
They could not put their own words there.

## Putting it on Cloudflare

You need the `nasby.app` domain in your Cloudflare account, and from Apple's developer site an APNs key: the `.p8` file, its
Key ID and your Team ID.

1. In Cloudflare's dashboard open **Workers & Pages**, then **Create**, and start from **Hello World**. Name it `nasby-push` and
   press **Deploy**.
2. Press **Edit code**, delete what is there, paste all of `worker.js`, and press **Deploy**.
3. In the Worker's **Settings**, under **Variables and Secrets**, add three entries of type **Secret**:
   - `APNS_KEY`: the whole text of the `.p8` file, with its first and last lines
   - `APNS_KEY_ID`: the Key ID
   - `APNS_TEAM_ID`: the Team ID
4. In **Settings**, under **Domains & Routes**, add a **Custom domain**: `push.nasby.app`. Turn the `workers.dev` address off.
5. In **Settings**, under **Observability**, make sure logs are off.

Never put the key or the two IDs into a file in this repository.

To see that it answers, paste this into a terminal. It should print `The request is not a JSON object.`, or, if one of the three
secrets is missing, a sentence saying the relay is not set up.

```bash
curl -X POST https://push.nasby.app/v1/send -d '[]'
```

## Not verified

- That Cloudflare reaches Apple over HTTP/2, which Apple demands. It shows at the first real notification.
- The relay has only been tried with a stand-in for Apple, never on Cloudflare.
- The names of the dashboard's buttons are from memory and Cloudflare moves them now and then.

## Checking the code

`node relay/test.mjs` (Node 20 or newer).
