"""Local website accounts, scrypt passwords and revocable opaque sessions.

This private database is separate from knowledge exports. No signup endpoint,
implicit account creation, plaintext passwords or bearer credentials are stored.
"""
import functools
import threading
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import time

_POSIX_SECURITY = os.name == 'posix'


def _private(info, mode):
    return (not _POSIX_SECURITY
            or info.st_uid == os.getuid()
            and stat.S_IMODE(info.st_mode) == mode)


class LoginError(Exception):
    pass


def password_hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=131072, r=8, p=1,
                          maxmem=256*1024*1024, dklen=32)


def account_locked(method):
    @functools.wraps(method)
    def synchronized(self,*args,**kwargs):
        with self._lock:return method(self,*args,**kwargs)
    return synchronized


class WebAccounts:
    def __init__(self, path, *, clock=time.time, session_days=90):
        self._lock=threading.RLock();self.path=Path(path);self.clock=clock
        if type(session_days) is not int or not 1<=session_days<=90:
            raise ValueError('Session lifetime must be between 1 and 90 days')
        self.lifetime=session_days*86400
        if not self.path.parent.is_dir() or self.path.is_symlink():
            raise ValueError('Use a private local account database')
        if not self.path.exists():
            fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
        info=self.path.stat()
        if not stat.S_ISREG(info.st_mode) or not _private(info,0o600):
            raise ValueError('Account database must be owner-only')
        self.db=sqlite3.connect(self.path,isolation_level=None,check_same_thread=False)
        self.db.row_factory=sqlite3.Row
        self.db.execute('PRAGMA foreign_keys=ON')
        version=self.db.execute('PRAGMA user_version').fetchone()[0]
        if version not in (0,1,2):raise ValueError('Unknown account database version')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS accounts (
          username TEXT PRIMARY KEY, salt BLOB NOT NULL, password_hash BLOB NOT NULL,
          principal_id TEXT NOT NULL, scopes_json TEXT NOT NULL, revision INTEGER NOT NULL,
          enabled INTEGER NOT NULL CHECK(enabled IN(0,1)));
        CREATE TABLE IF NOT EXISTS web_sessions (
          digest TEXT PRIMARY KEY, username TEXT NOT NULL REFERENCES accounts(username),
          account_revision INTEGER NOT NULL, created_at REAL NOT NULL, expires_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS login_limits (
          bucket TEXT PRIMARY KEY, start REAL NOT NULL, failures INTEGER NOT NULL);
        ''')
        if version==0:self.db.execute('PRAGMA user_version=1')
        self._dummy_salt=secrets.token_bytes(16)

    @account_locked
    def close(self):self.db.close()

    @staticmethod
    def username(value):
        if not isinstance(value,str) or not re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}',value):
            raise LoginError('Invalid account or password')
        return value.lower()

    @staticmethod
    def password(value):
        if not isinstance(value,str) or not 12<=len(value)<=1024 or '\x00' in value:
            raise ValueError('Password must contain 12 to 1024 characters')
        return value

    @account_locked
    def create(self, username, password, *, principal_id, scope_ids):
        username=self.username(username);self.password(password)
        if not isinstance(principal_id,str) or not principal_id or not scope_ids or not all(isinstance(s,str) and s for s in scope_ids):
            raise ValueError('Explicit existing principal and scopes are required')
        salt=secrets.token_bytes(16)
        self.db.execute('INSERT INTO accounts VALUES (?,?,?,?,?,1,1)',
                        (username,salt,password_hash(password,salt),principal_id,json.dumps(sorted(set(scope_ids)))))

    @account_locked
    def change_password(self, username, old_password, new_password):
        username=self.username(username);self.password(new_password)
        row=self.db.execute('SELECT * FROM accounts WHERE username=? AND enabled=1',(username,)).fetchone()
        if not row or not isinstance(old_password,str) or len(old_password)>1024 or not hmac.compare_digest(password_hash(old_password,row['salt']),row['password_hash']):
            raise LoginError('Invalid account or password')
        self.reset_password(username,new_password)

    @account_locked
    def reset_password(self, username, password):
        username=self.username(username);self.password(password);salt=secrets.token_bytes(16)
        encoded=password_hash(password,salt)
        self.db.execute('BEGIN IMMEDIATE')
        try:
            if not self.db.execute('SELECT 1 FROM accounts WHERE username=?',(username,)).fetchone():raise LoginError('Account unavailable')
            self.db.execute('UPDATE accounts SET salt=?,password_hash=?,revision=revision+1 WHERE username=?',(salt,encoded,username))
            self.db.execute('DELETE FROM web_sessions WHERE username=?',(username,));self.db.execute('COMMIT')
        except BaseException:self.db.execute('ROLLBACK');raise

    @account_locked
    def login(self, username, password):
        username=self.username(username)
        if not isinstance(password,str) or not 1<=len(password)<=1024:raise LoginError('Invalid account or password')
        now=self.clock();buckets=[('account:'+hashlib.sha256(username.encode()).hexdigest(),5),('global',100)]
        for bucket,maximum in buckets:
            row=self.db.execute('SELECT start,failures FROM login_limits WHERE bucket=?',(bucket,)).fetchone()
            if row and now-row['start']<900 and row['failures']>=maximum:raise LoginError('Invalid account or password')
        row=self.db.execute('SELECT * FROM accounts WHERE username=?',(username,)).fetchone()
        verified=password_hash(password,self._dummy_salt if row is None else row['salt'])
        if row is None or not row['enabled'] or not hmac.compare_digest(verified,row['password_hash']):
            for bucket,_ in buckets:
                self.db.execute('''INSERT INTO login_limits VALUES (?,?,1) ON CONFLICT(bucket) DO UPDATE SET
                start=CASE WHEN ?-start>=900 THEN ? ELSE start END,
                failures=CASE WHEN ?-start>=900 THEN 1 ELSE failures+1 END''',(bucket,now,now,now,now))
            raise LoginError('Invalid account or password')
        self.db.execute('DELETE FROM login_limits WHERE bucket=?',(buckets[0][0],))
        self.db.execute('DELETE FROM web_sessions WHERE expires_at<=?',(now,))
        token=secrets.token_urlsafe(32);digest=hashlib.sha256(token.encode()).hexdigest()
        self.db.execute('INSERT INTO web_sessions VALUES (?,?,?,?,?)',(digest,username,row['revision'],now,now+self.lifetime))
        return token

    @account_locked
    def session(self, token):
        if not isinstance(token,str) or not re.fullmatch('[A-Za-z0-9_-]{43}',token):raise LoginError('Login required')
        digest=hashlib.sha256(token.encode()).hexdigest()
        row=self.db.execute('''SELECT a.*,s.expires_at FROM web_sessions s JOIN accounts a ON a.username=s.username
          WHERE s.digest=? AND s.expires_at>? AND a.enabled=1 AND a.revision=s.account_revision''',(digest,self.clock())).fetchone()
        if row is None:raise LoginError('Login required')
        return {'username':row['username'],'principal_id':row['principal_id'],'scope_ids':json.loads(row['scopes_json']),
                'expires_at':row['expires_at'],'digest':digest,'csrf':hashlib.sha256(('csrf:'+token).encode()).hexdigest()}

    @account_locked
    def logout(self, token):
        if isinstance(token,str):self.db.execute('DELETE FROM web_sessions WHERE digest=?',(hashlib.sha256(token.encode()).hexdigest(),))
