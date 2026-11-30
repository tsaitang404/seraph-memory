"""Conservative credential labels/common key formats, not complete secret classification."""
import re

CREDENTIAL_PATTERN=re.compile(r'(?i)(?:api[_-]?key|(?:access|refresh)[_-]?token|token|secret|password|passphrase|private[_-]?key|密码|密钥)\s*[:=]\s*\S+|Bearer\s+[A-Za-z0-9._-]{16,}|-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----|\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,}|\beyJ[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+')


def credential_like(value): return bool(CREDENTIAL_PATTERN.search(value.replace(chr(34),'')))


def mask_credential_lines(content):
    result=[];private=False
    for line in content.splitlines(keepends=True):
        if re.search(r'-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----',line,re.I):private=True
        result.append(''.join('\n' if c=='\n' else ' ' for c in line) if private or credential_like(line) else line)
        if re.search(r'-----END (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----',line,re.I):private=False
    return ''.join(result)
