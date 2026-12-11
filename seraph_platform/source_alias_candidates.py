"""Bounded exact source-name hints. No entity creation, reuse or identity proof."""
from collections import deque
import hashlib
import unicodedata
from .core import fail, digest
from .entity_aliases import EntityAliases, SYSTEM, normalize
from .privacy import mask_credential_lines

MAX_ROWS=5000
MAX_BYTES=1048576
MAX_NODES=131072
MAX_TEXT=1000000
MAX_STEPS=2000000


def folded(value):
    """Match display/canonical forms without losing original Unicode offsets.

    Per-character decomposition handles composed/decomposed spellings and
    casefold expansion. Arbitrary combining-mark reordering and compatibility
    forms absent from both stored spellings are intentionally not fuzzy recall.
    """
    result=[];positions=[]
    for offset,char in enumerate(value):
        for token in unicodedata.normalize('NFD',unicodedata.normalize('NFD',char).casefold()):
            token=' ' if token.isspace() else token
            if token==' ' and result and result[-1]==' ':
                positions[-1]=(positions[-1][0],offset+1)
            else:
                result.append(token);positions.append((offset,offset+1))
            if len(result)>MAX_TEXT:fail('ALIAS_SCAN_LIMIT','Source normalization exceeds the complete bounded scan.')
    return ''.join(result),positions


def ascii_word(char):return char.isascii() and (char.isalnum() or char=='_')


class Matcher:
    def __init__(self,patterns):
        self.edges=[{}];self.failure=[0];self.outputs=[set()]
        for pattern,keys in sorted(patterns.items()):
            node=0
            for char in pattern:
                if char not in self.edges[node]:
                    if len(self.edges)>=MAX_NODES:fail('ALIAS_SCAN_LIMIT','Alias matcher exceeds the complete bounded inventory.')
                    self.edges[node][char]=len(self.edges);self.edges.append({});self.failure.append(0);self.outputs.append(set())
                node=self.edges[node][char]
            self.outputs[node].update((len(pattern),key) for key in keys)
        pending=deque(self.edges[0].values());total=sum(map(len,self.outputs))
        while pending:
            node=pending.popleft()
            for char,child in self.edges[node].items():
                pending.append(child);parent=self.failure[node]
                while parent and char not in self.edges[parent]:parent=self.failure[parent]
                self.failure[child]=self.edges[parent].get(char,0)
                self.outputs[child].update(self.outputs[self.failure[child]])
                total+=len(self.outputs[child])
                if total>MAX_NODES:fail('ALIAS_SCAN_LIMIT','Alias overlap exceeds the complete bounded matcher.')

    def find(self,masked,original):
        value,positions=folded(masked);hits={};node=0;steps=0
        for offset,char in enumerate(value):
            while node and char not in self.edges[node]:node=self.failure[node]
            node=self.edges[node].get(char,0)
            steps+=1+len(self.outputs[node])
            if steps>MAX_STEPS:fail('ALIAS_SCAN_LIMIT','Source matching exceeds the complete scan budget; no absence was proved.')
            for size,key in self.outputs[node]:
                if key in hits:continue
                left=offset-size+1
                if left<0:continue
                # Prevent ascii names such as prod matching inside production.
                # CJK names may occur without whitespace in ordinary prose.
                if left and ascii_word(value[left]) and ascii_word(value[left-1]):continue
                if offset+1<len(value) and ascii_word(char) and ascii_word(value[offset+1]):continue
                start=positions[left][0];end=positions[offset][1]
                quote=original[start:end]
                if masked[start:end]!=quote or not quote or len(quote)>200:continue
                # Reject partial casefold expansion (s inside ß) and anything
                # not canonically the stored alias, regardless of trie match.
                from .core import PlatformError
                try:equivalent=normalize(quote)['normalized_alias']==key
                except PlatformError:equivalent=False
                if equivalent:hits[key]=dict(start=start,end=end,quote=quote)
        return hits


class SourceAliasCandidates:
    def __init__(self,store):self.store=store

    def get(self,session,scope_id,*,source_id,source_revision,limit=80):
        if type(limit) is not int or not 1<=limit<=80:fail('INPUT_INVALID','Display 1 to 80 source alias candidates.')
        with self.store.transaction(read_only=True):
            source=self.store.get_source(session,scope_id,source_id,source_revision)
            content=source['content']
            if len(content.encode())>MAX_BYTES or hashlib.sha256(content.encode()).hexdigest()!=source['content_hash']:
                fail('IMPORT_INTEGRITY','Source exceeds its scan bound or differs from its historical digest.')
            from .alias_inventory import stamp
            stamp(self.store,scope_id,max_heads=MAX_ROWS,max_bytes=MAX_BYTES)
            rows=self.store.db.execute('''SELECT a.* FROM entity_aliases a JOIN sources s ON s.id=a.source_id AND s.scope_id=a.scope_id AND s.current_revision=a.source_revision
                WHERE a.scope_id=? AND NOT EXISTS(SELECT 1 FROM forgetting_source_blocks b WHERE b.scope_id=a.scope_id AND b.source_id=a.source_id AND b.source_revision=a.source_revision) ORDER BY a.entity_id,a.normalized_alias LIMIT ?''',(scope_id,MAX_ROWS+1)).fetchall()
            if len(rows)>MAX_ROWS:fail('ALIAS_INVENTORY_LIMIT','Alias inventory exceeds the complete bounded scan; no absence was proved.')
            used=0;patterns={};versions={};inventory={};api=EntityAliases(self.store)
            for row in rows:
                used+=len(row['normalized_alias'].encode())+len(row['display_alias'].encode())
                if used>MAX_BYTES:fail('ALIAS_INVENTORY_LIMIT','Alias inventory exceeds the complete byte budget.')
                key=row['entity_id']
                if key not in versions:
                    current=api.get(session,scope_id,entity_id=key)
                    entity=self.store.get_entity(session,scope_id,key)
                    versions[key]=dict(entity_id=key,entity_revision=entity['current_revision'],alias_source_id=row['source_id'],aliases_revision=current['revision'],aliases_digest=digest(current['aliases']))
                if versions[key]['aliases_revision']!=row['source_revision']:fail('IMPORT_INTEGRITY','Alias inventory differs from its exact current version.')
                normalized=row['normalized_alias'];inventory.setdefault(normalized,[]).append(dict(versions[key],display_alias=row['display_alias'],normalized_alias=normalized))
                for form in (row['display_alias'],normalized):
                    pattern,_=folded(form)
                    patterns.setdefault(pattern,set()).add(normalized)
            hits=Matcher(patterns).find(mask_credential_lines(content),content) if patterns else {}
            items=[]
            for key in sorted(hits):
                for item in inventory[key]:items.append(dict(item,**hits[key],requires_identity_review=True))
            items.sort(key=lambda item:(item['start'],item['end'],item['entity_id'],item['normalized_alias']))
            return dict(schema='seraph.source-alias-candidates/2',inventory_scope='usable_alias_sources',source_id=source['source_id'],source_revision=source_revision,source_digest=source['content_hash'],
                items=items[:limit],matched_candidate_count=len(items),truncated=len(items)>limit,examined_alias_count=len(rows),inventory_scan_complete=True,
                rule='exact-casefold-source-alias-mentions/1',candidate_only=True,identity_proven=False,automatic_changes=False,absence_proves_distinct_identity=False,
                normalization_recall_complete=False)
