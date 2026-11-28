#!/usr/bin/env python3
"""Check phpList address selection and database updates without a live server."""

import importlib.util
import os
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "overlay/usr/lib/inithooks/bin/phplist.py"
cache_values = {}
statements = []
answers = []
errors = []
defaults = []
email_defaults = []
messages = []
admin_email = "current@qa.invalid"


class Dialog:
    def __init__(self, *args):
        pass

    def get_input(self, title, prompt, default):
        defaults.append(default)
        return answers.pop(0)

    def error(self, message):
        errors.append(message)

    def get_email(self, title, prompt, default):
        email_defaults.append(default)
        return default

    def get_password(self, title, prompt):
        return "synthetic-password"

    def msgbox(self, title, message):
        messages.append(message)


class MySQL:
    def execute(self, sql, values=None, output=False):
        statements.append((sql, values))
        if output:
            if 'FROM phplist.admin' in sql:
                return [{'email': admin_email}] if admin_email is not None else []
            return [{'value': 'old.qa.invalid'}]


inithooks = types.ModuleType("libinithooks")
inithooks.inithooks_cache = types.SimpleNamespace(
    read=lambda key: cache_values.get(key, ""),
    write=lambda key, value: cache_values.__setitem__(key, value),
)
dialog = types.ModuleType("libinithooks.dialog_wrapper")
dialog.Dialog = Dialog
mysql = types.ModuleType("mysqlconf")
mysql.MySQL = MySQL
sys.modules.update({"libinithooks": inithooks,
                    "libinithooks.dialog_wrapper": dialog,
                    "mysqlconf": mysql})
spec = importlib.util.spec_from_file_location("phplist_setup", HELPER)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class AddressTests(unittest.TestCase):
    def setUp(self):
        global admin_email
        admin_email = "current@qa.invalid"
        cache_values.clear()
        statements.clear()
        answers.clear()
        errors.clear()
        defaults.clear()
        email_defaults.clear()
        messages.clear()

    def run_setup(self, domain):
        with patch.object(sys, "argv", [str(HELPER), "--pass=test-password",
                                      "--email=admin@qa.invalid", "--domain=" + domain]):
            module.main()

    def test_preseed_updates_subscriber_website(self):
        self.run_setup("https://mail.qa.invalid:8443/")
        self.assertEqual(cache_values["APP_DOMAIN"], "mail.qa.invalid:8443")
        self.assertEqual(statements[-1][1], ("mail.qa.invalid:8443",))
        subscribe = next(values for sql, values in statements
                         if values and values[0] == 'subscribeurl')
        self.assertEqual(subscribe, ('subscribeurl', 'https://mail.qa.invalid:8443/?p=subscribe',
                                     'https://old.qa.invalid/?p=subscribe', 'http://old.qa.invalid/?p=subscribe',
                                     'https://www.example.com/?p=subscribe',
                                     'http://www.example.com/?p=subscribe'))

    def test_generated_domain_and_sender_defaults_follow_setup(self):
        self.run_setup("mail.qa.invalid")
        domain = next(values for sql, values in statements if 'VALUES ("domain"' in sql)
        self.assertEqual(domain, ('mail.qa.invalid', 'old.qa.invalid', 'localhost', 'www.example.com'))
        header = [values for sql, values in statements if 'item="pageheader"' in sql]
        self.assertIn(('href="http://old.qa.invalid" title="Visit our website"',
                       'href="https://mail.qa.invalid" title="Visit our website"'), header)
        sender = next(values for sql, values in statements if values and len(values) == 5
                      and values[1] == 'message_from_address')
        self.assertEqual(sender, ('admin@qa.invalid', 'message_from_address',
                                  'mail@example.com', 'admin@example.com', 'admin@example.com'))

    def test_reconfigure_tracks_previous_admin_email(self):
        with patch.dict(os.environ, {"_TURNKEY_RECONFIGURE": "1"}), \
                patch.object(sys, "argv", [str(HELPER), "--pass=test-password",
                                          "--email=new@qa.invalid", "--domain=new.qa.invalid"]):
            module.main()
        sender = next(values for sql, values in statements if values and len(values) == 5
                      and values[1] == 'message_from_address')
        self.assertEqual(sender[-1], 'current@qa.invalid')

    def test_invalid_interactive_input_reprompts(self):
        answers.extend(["www.example.com", "mail.qa.invalid"])
        self.run_setup("")
        self.assertEqual(len(errors), 1)
        self.assertEqual(statements[-1][1], ("mail.qa.invalid",))

    def test_invalid_preseed_changes_nothing(self):
        with self.assertRaises(SystemExit):
            self.run_setup("DEFAULT")
        self.assertFalse(cache_values)
        self.assertFalse(statements)

    def test_default_https_port_and_build_placeholder(self):
        self.assertEqual(module.server_address("mail.qa.invalid:443")[0], "mail.qa.invalid")
        self.assertEqual(module.server_address("localhost")[0], "localhost")

    def test_interactive_retry_with_persistent_default(self):
        answers.append("mail.qa.invalid")
        with patch.dict(os.environ, {"_TURNKEY_INIT": "1"}), patch.object(sys.stdin, "isatty", return_value=True):
            self.run_setup("DEFAULT")
        self.assertEqual(statements[-1][1], ("mail.qa.invalid",))

    def test_build_cache_address_is_not_offered(self):
        cache_values["APP_DOMAIN"] = "localhost"
        answers.append("mail.qa.invalid")
        self.run_setup("")
        self.assertEqual(defaults, [""])

    def test_reconfiguration_offers_current_address(self):
        cache_values["APP_DOMAIN"] = "mail.qa.invalid"
        answers.append("mail.qa.invalid")
        self.run_setup("")
        self.assertEqual(defaults, ["mail.qa.invalid"])

    def test_reconfiguration_preserves_live_email_not_stale_cache(self):
        cache_values.update(APP_DOMAIN="mail.qa.invalid", APP_EMAIL="stale@qa.invalid")
        answers.append("mail.qa.invalid")
        with patch.dict(os.environ, {"_TURNKEY_RECONFIGURE": "1"}), \
                patch.object(sys, "argv", [str(HELPER), "--pass=synthetic-password"]):
            module.main()
        self.assertEqual(email_defaults, ["current@qa.invalid"])
        self.assertEqual(cache_values["APP_EMAIL"], "current@qa.invalid")
        self.assertFalse(any('UPDATE phplist.admin SET email' in sql
                             for sql, _ in statements))

    def test_reconfiguration_without_original_admin_still_updates_address(self):
        global admin_email
        admin_email = None
        answers.append("mail.qa.invalid")
        with patch.dict(os.environ, {"_TURNKEY_RECONFIGURE": "1"}), \
                patch.object(sys, "argv", [str(HELPER)]):
            module.main()
        self.assertTrue(messages)
        self.assertFalse(any('UPDATE phplist.admin SET' in sql
                             for sql, _ in statements))
        self.assertEqual(cache_values["APP_DOMAIN"], "mail.qa.invalid")


if __name__ == "__main__":
    unittest.main()
