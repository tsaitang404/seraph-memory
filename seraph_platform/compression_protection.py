"""Deterministic preservation, not semantic proof that every important fact survived."""
import re
from .core import fail
from .privacy import credential_like

OPEN='<!-- seraph:preserve -->'
CLOSE='<!-- /seraph:preserve -->'
MARKERS=re.compile(re.escape(OPEN)+'|'+re.escape(CLOSE))
TASK=re.compile(r'^(\s*)(?:[-+*]|\d+[.)])\s+\[ \]\s+\S')


def protected_parts(content):
    parts=[];start=None
    for match in MARKERS.finditer(content):
        if match.group()==OPEN:
            if start is not None:fail('COMPRESSION_PROTECTION_INVALID','Protected blocks must be balanced and cannot nest.')
            start=match.start()
        else:
            if start is None:fail('COMPRESSION_PROTECTION_INVALID','Protected blocks must be balanced and cannot nest.')
            parts.append(content[start:match.end()]);start=None
    if start is not None:fail('COMPRESSION_PROTECTION_INVALID','Protected blocks must be balanced and cannot nest.')
    lines=content.splitlines(keepends=True)
    for index,line in enumerate(lines):
        match=TASK.match(line)
        if match is None:continue
        end=index+1;indent=len(match[1].expandtabs(4))
        while end<len(lines) and lines[end].strip() and len(lines[end].expandtabs(4))-len(lines[end].expandtabs(4).lstrip())>indent:end+=1
        parts.append(''.join(lines[index:end]).rstrip('\r\n'))
    parts=list(dict.fromkeys(parts))
    if any(credential_like(part) for part in parts):
        fail('COMPRESSION_PROTECTED','Protected content requires private review before compression.')
    return parts


def validate_preservation(original,summary):
    if any(part not in summary for part in protected_parts(original)):
        fail('COMPRESSION_PROTECTED','Summary omitted protected content; the original cache is retained.')
    # Preserve valid marker syntax for subsequent compression passes too.
    protected_parts(summary)
