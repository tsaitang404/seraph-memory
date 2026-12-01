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


def matching_keys(store,scope,namespace,external_key):
    """Complete bounded key observation; caller holds an authorized transaction."""
    if namespace!=DOMAIN_NAMESPACE:
        old=store.db.execute('SELECT e.* FROM entity_keys k JOIN entities e ON e.id=k.entity_id WHERE k.scope_id=? AND k.namespace=? AND k.external_key=?',
            (scope,namespace,external_key)).fetchone()
        return external_key,({old['id']:old} if old else {}),int(old is not None),0
    key=domain_key(external_key)
    rows=store.db.execute('SELECT k.external_key,e.* FROM entity_keys k JOIN entities e ON e.id=k.entity_id WHERE k.scope_id=? AND k.namespace=? ORDER BY k.external_key LIMIT ?',
        (scope,namespace,DOMAIN_SCAN_LIMIT+1)).fetchall()
    if len(rows)>DOMAIN_SCAN_LIMIT:fail('IDENTITY_NAMESPACE_LIMIT','Domain key inventory exceeds the bounded check; review before registration rather than trust a partial scan')
    matches={};invalid=0
    for row in rows:
        try:existing=domain_key(row['external_key'])
        except PlatformError as error:
            if error.code!='IDENTITY_KEY_INVALID':raise
            invalid+=1;continue
        if existing==key:matches[row['id']]=row
    return key,matches,len(rows),invalid


def registration_key(store,scope,namespace,external_key):
    """Creation rechecks the same snapshot rules, never a cached lookup grant."""
    key,matches,_,_=matching_keys(store,scope,namespace,external_key)
    if len(matches)>1:fail('IDENTITY_AMBIGUOUS','Multiple existing entities share the normalized domain key; review original identities without automatic merging')
    return key,next(iter(matches.values()),None)


class EntityIdentity:
    def __init__(self,store):self.store=store

    def lookup(self,session,scope_id,*,namespace,external_key,type_key=None,limit=20):
        from .core import text
        namespace=text(namespace,'namespace');external_key=text(external_key,'external_key',254 if namespace==DOMAIN_NAMESPACE else 200)
        if type_key is not None:type_key=text(type_key,'type_key')
        if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use a candidate display limit from 1 to 100')
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            key,matches,examined,invalid=matching_keys(self.store,scope_id,namespace,external_key)
            count=len(matches);status='absent' if not count else 'matched' if count==1 else 'ambiguous'
            if count==1 and type_key is not None and next(iter(matches.values()))['type_key']!=type_key:status='type_conflict'
            items=[]
            for entity_id in sorted(matches)[:limit]:
                entity=self.store.get_entity(session,scope_id,entity_id)
                items.append({'entity_id':entity_id,'revision':entity['current_revision'],'type_key':entity['type_key'],
                    'name':entity['name'],'type_compatible':None if type_key is None else entity['type_key']==type_key})
            return {'namespace':namespace,'canonical_external_key':key,'status':status,'matched_entity_count':count,
                'items':items,'has_more':count>limit,'scan_complete':True,'examined_key_count':examined,'invalid_legacy_key_count':invalid,
                'rule':'domain-idna2008-uts46-nontransitional/v1' if namespace==DOMAIN_NAMESPACE else 'adapter-exact/v1',
                'requires_identity_review':status in ('ambiguous','type_conflict'),'snapshot_only':True,
                'absence_proves_distinct_identity':False,'identity_verification_performed':False,
                'registration_performed':False,'automatic_changes':False,'fresh_registration_check_required':True}
