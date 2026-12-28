# Accounts in the iPhone app: design

2026-12-26. Follows `2026-12-25-accounts-design.md`, which the server and the web app already have on `main`.
Approved by the owner 2026-12-26, with all of the account management in the app.

## Why

The app knows two kinds of account, "can look" and "can look and file". With the new accounts it would keep a
Contributor from uploading and treat an Admin as an editor. The aim: everybody sees in the app exactly what they may
do, and the owner can manage accounts from the phone as on the web.

**Not part of this:** passkeys inside the app (they open in the browser, as now), changes to the server, a release.
**It has failed if** somebody loses their photo backup, offline files or signature over a changed name, the app offers
what the NAS refuses or hides what it allows, or anything gets worse on a NAS that hasn't updated.

## Approaches

For managing other people:

1. **All of it in the app (the owner's pick).** The most work; nothing sends you to the web, and it's what the accounts
   design of 25 December says.
2. **Quick fixes only** (new password, sign out, turn off), the rest as the web's page. Less to build, two places to look.

For knowing what a NAS can do (builder's call): **ask what it says, not its version.** `/api/me` has `rights` or it
hasn't. `main` still calls itself 0.26.0, so the number would be wrong today.

## What it does

- **Signing in.** The name box shows when the NAS has other accounts or the owner has a sign-in name. The owner can
  leave it empty.
- **A new NAS.** The first page asks for name, sign-in name, optional email and password together. A NAS from before
  this gets the password alone, as now.
- **Asked once, of the owner.** After signing in, while the NAS says a name is missing: "Finish your account", with
  name, sign-in name and optional email. The password stays, nobody is signed out. "Continue for now" shows only when
  saving failed; it's asked again at the next sign-in. Not asked while the NAS can't be reached.
- **What's offered** follows the six switches and the folders, as the web app does:
  - In their own private folder a person can add, organize and delete whatever their switches are, and share it with
    other accounts. A link for people without an account always takes the Share switch.
  - What somebody shared from their private folder is for looking only.
  - What works on files from everywhere (Review, duplicates, names of people, playlists, saved searches) is closed to
    someone kept to some folders.
  - With several files picked, an action shows only if it's allowed for every one of them.
  - The same goes for photo backup, the share sheet, phones that send files, and the NAS in Apple's Files app.
- **An Admin** gets what the owner has, private folders included, except: the owner's account and security, locked
  folders, off-site copies and their passphrase, the email accounts OneNAS uses, moving to a new NAS, restoring a
  backup, and passwords in a settings file.
- **Your account** opens from your name at the top of Settings: name, role, sign-in name, password, passkeys (browser),
  where you're signed in, sign out. The owner and Admins also have two-step sign-in and "Other people"; the owner also
  password reset. Everybody else reads in words what they can and can't do, and whom to ask.
- **Other people**, for the owner and Admins: the list with role, folders, last sign-in, "Off", "Ends" and "Ended"; Add
  someone; and one person's page with folders, role, switches, sensitive photos, last day, Menu & options, names, where
  they're signed in, new password, sign out everywhere, two-step off, turn off, delete. Only the owner makes or changes
  an Admin. Neither "Everything" nor "Only some folders" is preselected for somebody new.
- **Settings** follows the web's order since 0.29.0, which the owner picked (`2026-12-26-security-menu-design.md`): **Security** with
  Accounts, Sharing and Activity, and Connections under System. What you sign in with is on Your account and nowhere
  else; Activity has everyone's signed-in browsers and what happened. An older NAS keeps the old pages and names.

## Older NASes

On one without the switches (0.23.4 to 0.26.0) everything stays as it is today: two roles, the old account form, no
question about a name, no own private-folder exception. The app moves over by itself when the NAS updates, and back if
it's put back.

## Who somebody is

What the iPhone keeps for a person (photo backup, offline files, searches, options, Ask, signature) is filed under the
name they sign in with, never the name shown. What's kept already stays found.

## Mockup

`iphone-accounts-mockup.html` and `.png`, in the session's notes and not in the repo: seven screens with made-up people.

## Left to the builder

Exact wording where the web has none, spacing, and how the pages are split into files. Words the web has are used as they are.
