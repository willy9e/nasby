"""Sending email: password reset codes, and a notice whenever the password is reset.

Any SMTP account works. Left blank, the user name and password are the email-import account's
(Settings → Connections), and the server is guessed from its IMAP server (imap.gmail.com →
smtp.gmail.com). Gmail, iCloud and Outlook need an app password, not your normal one."""
import base64
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import make_msgid

from . import config


class SendError(Exception):
    pass


def account():
    host = config.SMTP_HOST
    if not host and config.MAIL_HOST:
        host = {"imap.gmail.com": "smtp.gmail.com", "imap.mail.me.com": "smtp.mail.me.com",
                "outlook.office365.com": "smtp.office365.com", "imap-mail.outlook.com": "smtp-mail.outlook.com",
                "imap.mail.yahoo.com": "smtp.mail.yahoo.com", "imap.fastmail.com": "smtp.fastmail.com"}.get(
                    config.MAIL_HOST.lower(), config.MAIL_HOST.lower().replace("imap.", "smtp.", 1) if config.MAIL_HOST.lower().startswith("imap.") else "")
    user = config.SMTP_USER or config.MAIL_USER
    pw = config.SMTP_PASSWORD or (config.MAIL_PASSWORD if not config.SMTP_USER or config.SMTP_USER == config.MAIL_USER else "")
    pw = pw.replace("\u00a0", " ")                    # the spaces in an app password, as some pages have them
    return host, config.SMTP_PORT or 587, user, pw, config.SMTP_FROM or user


def ready():
    host, _, user, pw, sender = account()
    return bool(host and user and pw and "@" in (sender or ""))


def _login(s, user, pw):
    if (user + pw).isascii():
        s.login(user, pw)
        return
    # smtplib sends plain letters only. A server with PLAIN takes the others too, in UTF-8.
    s.ehlo_or_helo_if_needed()
    if "PLAIN" not in s.esmtp_features.get("auth", "").upper().split():
        raise SendError("The email server doesn't take a user name or password with a letter like ö in it. "
                        "Use an app password, or change yours to plain letters, digits and signs.")
    code, said = s.docmd("AUTH", "PLAIN " + base64.b64encode(f"\0{user}\0{pw}".encode()).decode())
    if code != 235:
        raise smtplib.SMTPAuthenticationError(code, said)


# Mailbox names that are nobody's: cut out, they would take what went wrong with them ("Unable to send …")
_NOBODY = {"mail", "email", "smtp", "reply", "noreply"}


def _names(addresses, domains=True) -> set[str]:
    """What would name the people behind these addresses without the @: what stands before it, the words in that (jane.doe
    is “Jane Doe” to many a server) or in a name written with the address, and with domains=True the domain, which can
    carry a family's name. A login without an @ is nobody's name: Cloudflare's is api_token, and its errors are about one."""
    found: set[str] = set()
    for a in (str(a or "") for a in addresses):
        for local, domain in re.findall(r'([^\s<>,;"@]+)@([^\s<>,;"@]+)', a):     # a field may hold more than one
            found |= {local, re.sub(r"[\W_]", "", local), *re.findall(r"[^\W\d_]{3,}", local)}     # jane.doe, janedoe
            if domains:
                found.add(domain)
        for written in re.findall(r"([^<>,;@]+)<", a):                              # Jane Doe <jd@…>
            found |= set(re.findall(r"[^\W\d_]{3,}", written))
    return {x for x in found if len(x) > 1 and x.lower() not in _NOBODY}


def _said(e, addresses=()) -> str:
    """The server's own words for why it refused, to go after ours: one line of 160 characters at most, with no address
    (the activity log keeps this, and masks them on purpose), not the names in the addresses it was about, not this
    account's user name or password, nor anything as long as a key. "" when the server said nothing."""
    words: bytes | str
    if isinstance(e, smtplib.SMTPRecipientsRefused):
        code, words = next(iter(e.recipients.values()), (0, b""))
    elif isinstance(e, smtplib.SMTPResponseException):
        code, words = e.smtp_code, e.smtp_error
    else:
        return ""
    text = words.decode("utf-8", "replace") if isinstance(words, bytes) else str(words)
    text = "".join(ch for ch in " ".join(text.split()) if ch.isprintable())
    _, _, user, pw, sender = account()
    # Some servers quote the sign-in back as it was sent, which is the password in other letters
    secret = [user, pw, "".join(pw.split()), *(base64.b64encode(x.encode()).decode() for x in (user, pw, f"\0{user}\0{pw}"))]
    for x in sorted({" ".join(x.split()) for x in secret} - {""}, key=len, reverse=True):
        text = re.sub(re.escape(x), "…", text, flags=re.I)
    if name := user.split("@")[0]:
        text = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", "…", text, flags=re.I)
    text = re.sub(r'(?:"[^"]*")?[^\s<>"]*(?:@|%40)[^\s<>]*', "…", text)
    # [^\W\d_] is a letter: jane is a name in DOE_JANE and jane85 too, but not inside another word
    # Not the domain this NAS sends from: that it isn't verified there is a common reason, and it can be read in Settings
    for x in sorted(_names(addresses) | _names([user, sender], domains=False), key=len, reverse=True):
        text = re.sub(rf"(?<![^\W\d_]){re.escape(x)}(?![^\W\d_])", "…", text, flags=re.I)
    text = re.sub(r"[A-Za-z0-9+/=_-]{24,}", "…", text)
    text = f"{code} {text}" if code > 0 and text else text
    return f". The server said: {text[:160].rstrip()}" if text else ""


def _connected(then, *addresses):
    """Sign in to the server and call then(connection), with errors in plain words. addresses: whom the message is for,
    whose names the server's words are kept free of."""
    host, port, user, pw, _ = account()
    ctx = ssl.create_default_context()
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, context=ctx, timeout=20) as s:
                _login(s, user, pw)
                then(s)
        else:
            with smtplib.SMTP(host, port, timeout=20) as s:
                s.starttls(context=ctx)               # never send the password unencrypted
                _login(s, user, pw)
                then(s)
    except smtplib.SMTPAuthenticationError as e:
        raise SendError("The email server didn't accept the user name or password (Gmail and iCloud need an app password)" + _said(e, addresses))
    except (smtplib.SMTPException, OSError, UnicodeError) as e:
        raise SendError(f"Couldn't send email through {host}:{port} ({type(e).__name__}){_said(e, addresses)}")


def _takes(s, sender, *others):
    """Whether the server takes these addresses: one with a letter like ö in it is news to many of them."""
    odd = next((a for a in (sender, *others) if not a.isascii()), None)
    if odd and not s.has_extn("smtputf8"):
        if odd != sender:                   # whom it goes to is masked, as in the log: what's sent from is in Settings
            from .reset import mask
            raise SendError(f"The email server doesn't take an address with a letter like ö in it, like {mask(odd)}. Use another one.")
        raise SendError(f"The email server doesn't take an address with a letter like ö in it, like {odd}. Use another one"
                        " to send from (Settings → Accounts → Password reset by email → Send as).")


def sign_in():
    """Check the account works, without sending anything."""
    def then(s):
        _takes(s, account()[4])
        s.noop()
    _connected(then)


def send(to, subject, body):
    host, _, user, pw, sender = account()
    if not (host and user and pw):
        raise SendError("Sending email isn't set up (Settings → Accounts → Password reset by email)")
    msg = EmailMessage()
    msg["From"] = f"Nasby <{sender}>"
    msg["To"] = to
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain=sender.split("@")[-1] if "@" in sender else "nasby.local")
    msg.set_content(body)

    def then(s):
        _takes(s, sender, to)
        s.send_message(msg)
    _connected(then, to)
