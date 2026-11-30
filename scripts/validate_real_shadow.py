"""One-shot authenticated read-only validation of an explicitly prepared disposable copy."""
import hashlib,http.client,json,os,secrets,threading,time
from pathlib import Path
from seraph_platform import PlatformStore,Session
from seraph_platform.service import ToolService,Credential,local_server
from seraph_platform.maintenance import ScopeMaintenance
from seraph_platform.migration_quarantine import source_held
from seraph_platform.retrieval import Retrieval

PROTECTED=('entities','entity_keys','entity_revisions','sources','source_revisions','assertions','assertion_keys',
           'assertion_revisions','assertion_evidence','acceptances','migration_review_holds','migration_review_resolutions')


def inventory(store):
    result={}
    for table in PROTECTED:
        rows=sorted(json.dumps(dict(r),sort_keys=True,ensure_ascii=True) for r in store.db.execute('SELECT * FROM '+table))
        result[table]={'rows':len(rows),'sha256':hashlib.sha256(json.dumps(rows).encode()).hexdigest()}
    return result


def validate_shadow(database,context,*,expected_sha256,expected_holds,expected_blocked_sources):
    database=Path(database)
    if (not database.is_absolute() or database.resolve()!=database or database.parent.resolve()!=database.parent
            or not database.is_file() or database.stat().st_uid!=os.getuid() or database.stat().st_mode&0o077
            or database.parent.stat().st_uid!=os.getuid() or database.parent.stat().st_mode&0o077 or database.stat().st_nlink!=1
            or any(Path(str(database)+s).exists() for s in ('-wal','-shm','-journal'))):
        raise ValueError('Use a closed private disposable copy')
    marker=database.parent/'shadow-source.json'
    if marker.is_symlink() or not marker.is_file() or marker.stat().st_uid!=os.getuid() or marker.stat().st_mode&0o077:raise ValueError('An explicit disposable-copy manifest is required')
    manifest=json.loads(marker.read_text())
    if manifest!={'copy_only':True,'source_sha256':expected_sha256,'context':context}:raise ValueError('Copy manifest differs')
    if hashlib.sha256(database.read_bytes()).hexdigest()!=expected_sha256:raise ValueError('Copy digest differs')
    store=PlatformStore(database);server=thread=None
    try:
        owner=Session(context['principal_id']);scope=context['scope_id'];batch=context['batch_id']
        row=store.db.execute("SELECT * FROM import_batches WHERE id=? AND scope_id=? AND state='committed'",(batch,scope)).fetchone()
        if not row:raise ValueError('Exact committed import context required')
        instance=row['instance_id'];before=inventory(store)
        holds=store.db.execute('SELECT review_id,source_id FROM migration_review_holds WHERE batch_id=?',(batch,)).fetchall()
        assert len(holds)==expected_holds
        blocked={r['source_id'] for r in holds if r['source_id'] is not None}
        assert len(blocked)==expected_blocked_sources
        assert all(source_held(store,scope,source) for source in blocked)
        assert store.db.execute('SELECT COUNT(*) FROM migration_review_resolutions').fetchone()[0]==0
        reader=store.provision_principal(owner,'Shadow read-only validation')
        store.set_grants(owner,reader,scope,['read'])
        maintenance=ScopeMaintenance(store);current=maintenance.get(owner,scope)
        maintenance.configure(owner,scope,frozen=True,expected_revision=current['revision'],reason='Disposable shadow reads only',operation_id='shadow-freeze')
        assert maintenance.get(owner,scope)['frozen'] is True
        token=secrets.token_urlsafe(48);expired=secrets.token_urlsafe(48)
        credentials=[Credential(hashlib.sha256(token.encode()).hexdigest(),reader,frozenset([scope]),time.time()+900),
            Credential(hashlib.sha256(expired.encode()).hexdigest(),reader,frozenset([scope]),time.time()-1)]
        service=ToolService(store,credentials,trilium_read_enabled=False,trilium_write_enabled=False)
        server=local_server(service);port=server.server_port
        thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        def rpc(method,params,credential=token):
            c=http.client.HTTPConnection('127.0.0.1',port,timeout=20)
            try:
                c.request('POST','/mcp',json.dumps({'jsonrpc':'2.0','id':1,'method':method,'params':params}),
                    {'Authorization':'Bearer '+credential,'Content-Type':'application/json','Accept':'application/json, text/event-stream','MCP-Protocol-Version':'2025-11-25'})
                r=c.getresponse();body=r.read(2000001);assert len(body)<=2000000
                return r.status,json.loads(body)
            finally:c.close()
        def call(name,arguments,credential=token,error=False):
            status,body=rpc('tools/call',{'name':name,'arguments':arguments},credential)
            if credential!=token:assert status==401;return None
            assert status==200;result=body['result'];assert result['isError'] is error
            if error:return result['content'][0]['text']
            return json.loads(result['content'][0]['text'])
        status,initialized=rpc('initialize',{'protocolVersion':'2025-11-25','capabilities':{},'clientInfo':{'name':'Seraph shadow validation','version':'1'}})
        assert status==200 and initialized['result']['protocolVersion']=='2025-11-25'
        queries={}
        pages_verified=0
        for query in ('poto','soul','Hermes','Cloudflare'):
            cursor=None;seen=set()
            while True:
                result=call('memory_search',{'scope_id':scope,'query':query,'layer':'L2','limit':100,'cursor':cursor})
                baseline=Retrieval(store).search(Session(reader),scope,query=query,layer='L2',limit=100,cursor=cursor)
                assert result==baseline
                assert all(e['source_id'] not in blocked for item in result['items'] for e in item['evidence'])
                ids={item['assertion_id'] for item in result['items']}
                assert len(ids)==len(result['items']) and not seen&ids
                next_cursor=result['next_cursor']
                assert next_cursor is None or (ids and next_cursor!=cursor)
                seen.update(ids);pages_verified+=1;cursor=next_cursor
                if cursor is None:break
            assert len(seen)==result['total']
            queries[query]=result['total']
        assert sum(queries.values())>0
        assert store.db.execute('SELECT COUNT(*) FROM acceptances').fetchone()[0]==0
        assert call('memory_search',{'scope_id':scope,'query':'Hermes','layer':'L3'})['total']==0
        held=[];after=None
        while True:
            page=call('migration_quarantine_list',{'scope_id':scope,'instance_id':instance,'limit':100,'after':after})
            assert page['automatic_release'] is False and page['resolved_total']==0
            held.extend(page['items']);after=page['next_after']
            assert len(held)<=expected_holds and len({r['review_id'] for r in held})==len(held)
            if after is None:break
        assert len(held)==len({r['review_id'] for r in held})==expected_holds
        deny=call('source_record',{'scope_id':scope,'system':'shadow.validation/1','external_id':'forbidden','content':'Forbidden synthetic write marker','operation_id':'shadow-denied-write'},error=True)
        assert deny in ('NOT_FOUND','SCOPE_FROZEN','FORBIDDEN')
        call('memory_search',{'scope_id':scope,'query':'poto'},credential=expired)
        call('memory_search',{'scope_id':scope,'query':'poto'},credential='invalid-shadow-token')
        outside=call('memory_search',{'scope_id':'00000000-0000-0000-0000-000000000000','query':'poto'},error=True)
        assert outside=='NOT_FOUND'
        assert inventory(store)==before
        server.shutdown();thread.join(10);assert not thread.is_alive();server.server_close();server=None
        store.close();store=PlatformStore(database)
        assert inventory(store)==before and ScopeMaintenance(store).get(owner,scope)['frozen'] is True
        assert not store.db.execute('PRAGMA foreign_key_check').fetchall()
        assert store.db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        return {'source_copy_sha256':expected_sha256,'mcp_initialized':True,'query_totals':queries,'recall_method':'lexical','query_pages_verified':pages_verified,'all_query_results_verified':True,
            'l3_auto_acceptance_absent':True,'real_resolutions_executed':0,'held_records_verified':len(held),'blocked_sources_verified':len(blocked),'write_denied':True,
            'invalid_and_expired_credentials_rejected':True,'scope_ceiling_verified':True,'protected_tables_unchanged':len(PROTECTED),
            'protected_rows_unchanged':sum(r['rows'] for r in before.values()),'reopen_verified':True,
            'model_calls':0,'trilium_calls':0,'credential_values_logged':False,'business_content_logged':False,
            'temporary_credentials_seconds':900,'copy_only':True,'formal_cutover':False}
    finally:
        if server is not None:
            if thread is not None and thread.is_alive():server.shutdown()
            server.server_close()
        if thread is not None:thread.join(10)
        store.close()
