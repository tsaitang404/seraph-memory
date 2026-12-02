"""Conservative credential labels/common key formats, not complete secret classification."""
import re

CREDENTIAL_PATTERN=re.compile(r'(?i)(?:api[_-]?key|(?:access|refresh)[_-]?token|token|secret|password|passphrase|private[_-]?key|密码|密钥)\s*[:=]\s*\S+|Bearer\s+[A-Za-z0-9._-]{16,}|-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----|\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,}|\beyJ[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+')


# Every ASCII match of the pattern above contains at least one of these
# literals (case-insensitive, after removing quotes). Keep all pattern branches
# covered when changing the classifier. Unicode case variants are folded only
# for a conservative negative gate; positive candidates still use the regex.
_ASCII_MARKERS=('api','token','secret','password','passphrase','private','bearer','sk-','eyj')


def credential_like(value):
    clean=value.replace(chr(34),'')
    if clean.isascii():
        lowered=clean.lower()
        markers=_ASCII_MARKERS
    else:
        # re.I adds dotted/dotless I, long S and Kelvin sign to ASCII case
        # pairs. casefold handles the latter two; map both I variants first.
        lowered=clean.replace('İ','i').replace('ı','i').casefold()
        markers=(*_ASCII_MARKERS,'密码','密钥')
    if not any(marker in lowered for marker in markers):return False
    return bool(CREDENTIAL_PATTERN.search(clean))


def mask_credential_lines(content):
    result=[];private=False
    for line in content.splitlines(keepends=True):
        if re.search(r'-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----',line,re.I):private=True
        result.append(''.join('\n' if c=='\n' else ' ' for c in line) if private or credential_like(line) else line)
        if re.search(r'-----END (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----',line,re.I):private=False
    return ''.join(result)
