"""Conservative credential-label guard, not a complete secret classification system."""
import re

CREDENTIAL_PATTERN=re.compile(r'(?i)(?:api[_-]?key|(?:access|refresh)[_-]?token|token|secret|password|passphrase|private[_-]?key|密码|密钥)\s*[:=]\s*\S+|Bearer\s+[A-Za-z0-9._-]{16,}')


def credential_like(value): return bool(CREDENTIAL_PATTERN.search(value.replace(chr(34),'')))


def mask_credential_lines(content):
    return ''.join(''.join('\n' if c=='\n' else ' ' for c in line) if credential_like(line) else line for line in content.splitlines(keepends=True))
