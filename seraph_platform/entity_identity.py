"""Core-owned strong-key rules; names and similarity are never identity proof."""
from .core import fail,PlatformError

DOMAIN_NAMESPACE='domain'
DOMAIN_SCAN_LIMIT=5000


def domain_key(value):
    # IDNA 2008 + nontransitional UTS46 deliberately keeps faß.de distinct
    # from fass.de. Python's built-in IDNA 2003 codec would conflate them.
    try:import idna
    except ImportError:fail('IDENTITY_NORMALIZER_UNAVAILABLE','Install the declared IDNA runtime dependency; do not fall back to an older normalization rule')
    try:
        if not isinstance(value,str) or not value or value!=value.strip():raise ValueError()
        key=idna.encode(value,uts46=True,transitional=False,std3_rules=True).decode('ascii').lower()
        if key.endswith('.'):key=key[:-1]
        if not key or len(key)>253:raise ValueError()
        # Domain identities must not be confused with transient IP addresses.
        import ipaddress
        try:ipaddress.ip_address(key)
        except ValueError:pass
        else:raise ValueError()
        return key
    except (idna.IDNAError,ValueError,UnicodeError):
        fail('IDENTITY_KEY_INVALID','Use a valid domain name, not a URL, IP address, wildcard or credential')


def registration_key(store,scope,namespace,external_key):
    """Return canonical key + uniquely matching existing row, in caller txn.

    Legacy key bytes and entity histories remain untouched. A complete bounded
    scan detects preexisting normalized collisions before any reuse or insert.
    """
    if namespace!=DOMAIN_NAMESPACE:
        old=store.db.execute('SELECT e.* FROM entity_keys k JOIN entities e ON e.id=k.entity_id WHERE k.scope_id=? AND k.namespace=? AND k.external_key=?',
            (scope,namespace,external_key)).fetchone()
        return external_key,old
    key=domain_key(external_key)
    rows=store.db.execute('SELECT k.external_key,e.* FROM entity_keys k JOIN entities e ON e.id=k.entity_id WHERE k.scope_id=? AND k.namespace=? ORDER BY k.external_key LIMIT ?',
        (scope,namespace,DOMAIN_SCAN_LIMIT+1)).fetchall()
    if len(rows)>DOMAIN_SCAN_LIMIT:fail('IDENTITY_NAMESPACE_LIMIT','Domain key inventory exceeds the bounded check; review before registration rather than trust a partial scan')
    matches={}
    for row in rows:
        try:existing=domain_key(row['external_key'])
        except PlatformError as error:
            if error.code!='IDENTITY_KEY_INVALID':raise
            continue
        if existing==key:matches[row['id']]=row
    if len(matches)>1:fail('IDENTITY_AMBIGUOUS','Multiple existing entities share the normalized domain key; review original identities without automatic merging')
    return key,next(iter(matches.values()),None)
