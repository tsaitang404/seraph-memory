"""Processing Skill reads distinguish drafts, immutable publication and builtin zero."""
from .core import digest
from .skills import BUILTINS,CONTRACTS,SEMVER

NAMES=frozenset({'skill_get','skill_list','skill_history'})
WRITES=frozenset({'skill_save_draft','skill_restore_draft','skill_publish'})


def schemas(obj):
    key={'type':'string','minLength':1};string={'type':'string'};count={'type':'integer','minimum':0}
    nullable=lambda value:{'anyOf':[{'type':'null'},value]}
    purpose={'type':'string','enum':list(CONTRACTS)}
    release=nullable(key);state={'type':'string','enum':['builtin','draft','published']}
    manifest=obj({'purpose':purpose,'instructions':key,'input_contract':key,'output_contract':key})
    skill=obj({'skill_id':key,'revision':count,'head_revision':count,'state':state,'release_version':release,
        'manifest':manifest,'content_digest':{'type':'string','pattern':'^[0-9a-f]{64}$'}})
    listing=obj({'items':{'type':'array','maxItems':100,'items':obj({'skill_id':key,'purpose':purpose,
        'head_revision':count,'published_revision':nullable(count),'release_version':release,
        'state':{'type':'string','enum':['builtin','draft','published','draft_only']}})},
        'has_more':{'type':'boolean'},'next_after':nullable(key)})
    history=obj({'items':{'type':'array','maxItems':100,'items':obj({'revision':{'type':'integer','minimum':1},
        'state':{'type':'string','enum':['draft','published']},'release_version':release,'reason':string,
        'created_at':{'type':'number'}})},'next_before':nullable({'type':'integer','minimum':1}),
        'builtin_available':{'type':'boolean'}})
    return {'skill_get':skill,'skill_list':listing,'skill_history':history}


def version_consistent(state,version):
    if state=='draft':return version is None
    if state=='builtin':return version=='builtin-v1'
    return version is not None and SEMVER.fullmatch(version) is not None


def write_consistent(name,value,arguments):
    packet={k:v for k,v in value.items() if k!='restored_from_revision'}
    if not consistent('skill_get',packet,None):return False
    state='published' if name=='skill_publish' else 'draft'
    if value['state']!=state or value['revision']<1 or value['revision']!=value['head_revision']:return False
    if arguments is None:return True
    if value['skill_id']!=arguments['skill_id'].strip() or value['revision']!=arguments['expected_revision']+1:return False
    if name=='skill_publish':return value['release_version']==arguments['release_version']
    if name=='skill_restore_draft':return value['restored_from_revision']==arguments['target_revision']
    return value['manifest']['purpose']==arguments['purpose'] and value['manifest']['instructions']==arguments['instructions'].strip()


def consistent(name,value,arguments):
    if name=='skill_get':
        manifest=value['manifest'];purpose=manifest['purpose'];rev=value['revision']
        if value['head_revision']<rev or not version_consistent(value['state'],value['release_version']):return False
        pair=(manifest['input_contract'],manifest['output_contract'])
        legacy=purpose=='adjust' and rev>0 and pair in (('seraph.adjustment-context/1','seraph.adjustment-proposal/1'),('seraph.adjustment-context/2','seraph.adjustment-proposal/1'))
        if (pair!=CONTRACTS[purpose] and not legacy) or digest(manifest)!=value['content_digest']:return False
        if (rev==0)!=(value['state']=='builtin'):return False
        if rev==0 and (value['skill_id'] not in BUILTINS or manifest!=BUILTINS[value['skill_id']]):return False
        if arguments is not None:
            if value['skill_id']!=arguments['skill_id'].strip():return False
            selected=arguments.get('skill_revision')
            if selected is not None and rev!=selected:return False
            if arguments.get('published',True) and value['state']=='draft':return False
            if selected is None and not arguments.get('published',True) and rev!=value['head_revision']:return False
        return True
    if name=='skill_history':
        from .tool_output_workbench import consistent as history_consistent
        if not history_consistent('cache_workbench_history',value,arguments):return False
        if arguments is not None and value['builtin_available']!=(arguments['skill_id'].strip() in BUILTINS):return False
        return all(version_consistent(row['state'],row['release_version']) for row in value['items'])
    rows=value['items'];keys=[r['skill_id'] for r in rows]
    if keys!=sorted(set(keys)):return False
    if value['has_more']:
        if not keys or value['next_after']!=keys[-1]:return False
    elif value['next_after'] is not None:return False
    if arguments is not None:
        if len(rows)>arguments.get('limit',50):return False
        if value['has_more'] and len(rows)!=arguments.get('limit',50):return False
        if arguments.get('after') is not None and any(k<=arguments['after'].strip() for k in keys):return False
    for row in rows:
        pub=row['published_revision'];state=row['state'];head=row['head_revision'];version=row['release_version']
        if (pub is None)!=(state=='draft_only'):return False
        if pub is None:
            if head==0 or version is not None:return False
        elif pub>head or not version_consistent('builtin' if pub==0 else 'published',version):return False
        if pub==0 and row['skill_id'] not in BUILTINS:return False
        if state=='builtin' and (head!=0 or pub!=0):return False
        if state=='published' and (pub!=head or head==0):return False
        if state=='draft' and (head==0 or pub==head):return False
    return True
