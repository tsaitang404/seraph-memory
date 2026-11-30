import json
from pathlib import Path
import tempfile
import unittest

from seraph_platform.web_auth import WebAccounts,LoginError


class AccountsTests(unittest.TestCase):
    def setUp(self):
        scratch=Path(__file__).resolve().parents[1]/'artifacts/web-tests';scratch.mkdir(parents=True,exist_ok=True)
        self.tmp=tempfile.TemporaryDirectory(dir=scratch);self.path=Path(self.tmp.name)/'accounts.db';self.now=1000
        self.a=WebAccounts(self.path,clock=lambda:self.now)
        self.password='fictional-test-passphrase-please-ignore'
        self.a.create('Admin',self.password,principal_id='existing-owner',scope_ids=['allowed-scope'])
    def tearDown(self):self.a.close();self.tmp.cleanup()
    def test_login_reopen_and_no_plaintext_storage(self):
        token=self.a.login('ADMIN',self.password);session=self.a.session(token)
        self.assertEqual(session['scope_ids'],['allowed-scope']);self.assertEqual(session['principal_id'],'existing-owner')
        self.a.close();self.a=WebAccounts(self.path,clock=lambda:self.now)
        self.assertEqual(self.a.session(token)['username'],'admin')
        raw=self.path.read_bytes();self.assertNotIn(token.encode(),raw);self.assertNotIn(self.password.encode(),raw)
        self.assertEqual(self.path.stat().st_mode&0o077,0)
    def test_logout_and_expiry(self):
        first=self.a.login('admin',self.password);second=self.a.login('admin',self.password)
        self.a.logout(first)
        with self.assertRaises(LoginError):self.a.session(first)
        self.a.session(second);self.now+=90*86400
        with self.assertRaises(LoginError):self.a.session(second)
    def test_change_password_revokes_all_sessions(self):
        first=self.a.login('admin',self.password);second=self.a.login('admin',self.password)
        self.a.change_password('admin',self.password,'different-fictional-password')
        for token in (first,second):
            with self.assertRaises(LoginError):self.a.session(token)
        with self.assertRaises(LoginError):self.a.login('admin',self.password)
        self.a.login('admin','different-fictional-password')
    def test_failed_attempts_survive_reopen(self):
        for _ in range(5):
            with self.assertRaises(LoginError):self.a.login('admin','incorrect')
        self.a.close();self.a=WebAccounts(self.path,clock=lambda:self.now)
        with self.assertRaises(LoginError):self.a.login('admin',self.password)
        self.now+=901;self.a.login('admin',self.password)
    def test_unknown_and_disabled_accounts_do_not_authenticate(self):
        with self.assertRaises(LoginError):self.a.login('missing',self.password)
        token=self.a.login('admin',self.password);self.a.db.execute('UPDATE accounts SET enabled=0')
        with self.assertRaises(LoginError):self.a.session(token)
        with self.assertRaises(LoginError):self.a.login('admin',self.password)
    def test_no_signup_or_authority_changes_by_login(self):
        with self.assertRaises(LoginError):self.a.login('attacker',self.password)
        self.assertEqual(self.a.db.execute('SELECT count(*) FROM accounts').fetchone()[0],1)
        with self.assertRaises(ValueError):self.a.create('weak','short',principal_id='p',scope_ids=['s'])
        with self.assertRaises(LoginError):self.a.session('admin')

    def test_unicode_password_roundtrip(self):
        password='仅用于本地测试的虚构密码十二字以上'
        self.a.reset_password('admin',password)
        self.a.session(self.a.login('admin',password))


if __name__=='__main__':unittest.main()
