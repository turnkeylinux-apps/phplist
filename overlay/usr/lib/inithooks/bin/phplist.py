#!/usr/bin/python3
"""Set PHPlist admin password, email and domain

Option:
    --pass=     unless provided, will ask interactively
    --email=    unless provided, will ask interactively
    --domain=   hostname or IP address people use to reach phpList
"""

import hashlib
import ipaddress
import os
import re
import sys
import getopt
from urllib.parse import urlsplit
from libinithooks import inithooks_cache


from libinithooks.dialog_wrapper import Dialog
from mysqlconf import MySQL

def usage(s=None):
    if s:
        print("Error:", s, file=sys.stderr)
    print("Syntax: %s [options]" % sys.argv[0], file=sys.stderr)
    print(__doc__, file=sys.stderr)
    sys.exit(1)

def server_address(value):
    """Validate the public address before using it in subscriber links."""
    error = "Enter the hostname or IP address people will use to open phpList."
    value = value.strip()
    try:
        address = urlsplit(value if "://" in value else "//" + value)
        host = address.hostname
        port = address.port
    except ValueError:
        return None, error
    if (not host or port == 0 or address.scheme not in ("", "https")
            or address.username or address.password or address.path not in ("", "/")
            or address.query or address.fragment):
        return None, error
    host = host.lower().rstrip(".")
    if host in ("example.com", "www.example.com", "setup.invalid", "default"):
        return None, error
    try:
        ip = ipaddress.ip_address(host)
        host = f"[{ip}]" if ip.version == 6 else str(ip)
    except ValueError:
        labels = host.split(".")
        if (len(host) > 253 or not all(
                re.fullmatch(r"(?!-)[a-z0-9-]{1,63}(?<!-)", label)
                for label in labels)):
            return None, error
    return host + (f":{port}" if port and port != 443 else ""), None


def current_admin_email():
    """Read the live phpList administrator email for reconfiguration."""
    result = MySQL().execute(
        'SELECT email FROM phplist.admin WHERE loginname="admin";', output=True)
    return result[0]['email'] if result else None


def main():
    try:
        opts, args = getopt.gnu_getopt(sys.argv[1:], "h",
                                       ['help', 'pass=', 'email=', 'domain='])
    except getopt.GetoptError as e:
        usage(e)

    email = ""
    domain = ""
    password = ""
    for opt, val in opts:
        if opt in ('-h', '--help'):
            usage()
        elif opt == '--pass':
            password = val
        elif opt == '--email':
            email = val
        elif opt == '--domain':
            domain = val

    reconfigure = bool(os.environ.get('_TURNKEY_RECONFIGURE'))
    previous_email = current_admin_email() if reconfigure else None
    missing_admin = reconfigure and previous_email is None
    if missing_admin:
        d = Dialog('TurnKey Linux - Reconfigure phpList')
        d.msgbox("phpList administrator",
                 "The original 'admin' account was not found. Manage existing "
                 "administrator accounts in phpList. You can still change "
                 "the phpList address here.")

    if not password and not missing_admin:
        d = Dialog('TurnKey Linux - First boot configuration')
        password = d.get_password(
            "PHPlist Password",
            "Enter new password for the PHPlist 'admin' account.")

    if not email and not missing_admin:
        if 'd' not in locals():
            d = Dialog('TurnKey Linux - First boot configuration')

        email = d.get_email(
            "PHPlist Email",
            "Enter email address for the PHPlist 'admin' account.",
            previous_email or "admin@example.com")

    # A persistent DEFAULT preseed can be corrected on an interactive retry.
    if (domain.upper() == "DEFAULT" and os.environ.get("_TURNKEY_INIT")
            and sys.stdin.isatty()):
        domain = ""
    if not domain:
        if 'd' not in locals():
            d = Dialog('TurnKey Linux - First boot configuration')
        current, _ = server_address(inithooks_cache.read('APP_DOMAIN') or "")
        # Earlier builds may have cached their temporary build-time address.
        if current in ("localhost", "127.0.0.1", "[::1]"):
            current = None
        while True:
            entered = d.get_input(
                "phpList address",
                "Enter the hostname or IP address subscribers will use to "
                "open phpList. Email and subscription links use this address. "
                "You can change it later in Advanced Menu > Reconfigure.",
                current or "")
            domain, message = server_address(entered)
            if not message:
                break
            d.error(message)
    else:
        domain, message = server_address(domain)
        if message:
            print("Invalid phpList address: " + message, file=sys.stderr)
            sys.exit(1)

    if not missing_admin:
        inithooks_cache.write('APP_EMAIL', email)
    inithooks_cache.write('APP_DOMAIN', domain)

    m = MySQL()
    if not missing_admin:
        password_hash = hashlib.sha256(password.encode()).hexdigest()
        m.execute('UPDATE phplist.admin SET password=%s WHERE loginname=\"admin\";', (password_hash,))
        if email != previous_email:
            m.execute('UPDATE phplist.admin SET email=%s WHERE loginname=\"admin\";', (email,))
    previous = m.execute('SELECT value FROM phplist.config WHERE item="website";', output=True)
    old_domain = previous[0]['value'] if previous else ''
    # Many defaults are absent until the first web request. Persist them now,
    # before phpList can derive a website from that request's Host header.
    m.execute('INSERT INTO phplist.config (item, value) VALUES ("domain", %s) '
              'ON DUPLICATE KEY UPDATE value=IF(value IN (%s, %s, %s), VALUES(value), value);',
              (domain, old_domain, 'localhost', 'www.example.com'))
    # phpList stores the default action links separately from the website.
    # Update only its standard generated links; leave customized URLs intact.
    for item, action in (
            ('blacklisturl', 'donotsend'), ('confirmationurl', 'confirm'),
            ('forwardurl', 'forward'), ('preferencesurl', 'preferences'),
            ('subscribeurl', 'subscribe'), ('unsubscribeurl', 'unsubscribe'),
            ('vcardurl', 'vcard')):
        suffix = '/?p=' + action
        m.execute('INSERT INTO phplist.config (item, value) VALUES (%s, %s) '
                  'ON DUPLICATE KEY UPDATE value=IF(value IN (%s, %s, %s, %s), VALUES(value), value);',
                  (item, 'https://' + domain + suffix,
                   'https://' + old_domain + suffix, 'http://' + old_domain + suffix,
                   'https://www.example.com' + suffix, 'http://www.example.com' + suffix))
    for placeholder in ('http://[WEBSITE]', 'http://localhost', 'https://localhost',
                        'http://www.example.com', 'https://www.example.com',
                        'http://' + old_domain, 'https://' + old_domain):
        m.execute('UPDATE phplist.config SET value=REPLACE(value, %s, %s) WHERE item="pageheader";',
                  ('href="' + placeholder + '" title="Visit our website"',
                   'href="https://' + domain + '" title="Visit our website"'))
    if not missing_admin:
        # Keep customized sender and notification addresses intact.
        old_email = previous_email or 'admin@example.com'
        for item in ('admin_address', 'message_from_address', 'message_replyto_address',
                     'notifyend_default', 'notifystart_default', 'report_address'):
            m.execute('UPDATE phplist.config SET value=%s WHERE item=%s AND value IN (%s, %s, %s);',
                      (email, item, 'mail@example.com', 'admin@example.com', old_email))
        m.execute('UPDATE phplist.config SET value=%s WHERE item="campaignfrom_default" AND value IN (%s, %s, %s);',
                  (email + ' TurnKey Linux', 'mail@example.com TurnKey Linux',
                   'admin@example.com TurnKey Linux', old_email + ' TurnKey Linux'))
    m.execute('INSERT INTO phplist.config (item, value) VALUES ("website", %s) '
              'ON DUPLICATE KEY UPDATE value=VALUES(value);', (domain,))

if __name__ == "__main__":
    main()
