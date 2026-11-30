#!/usr/bin/env python3
"""Explicit, read-only SSH capture into a private LOCAL migration directory.

No remote files or services are changed. Credentials stay in remote process
memory and are never included in the ZIP, stderr or summary. Source content is
private and must not be printed or added to version control.
"""
import argparse
import hashlib
import inspect
import json
import os
from pathlib import Path
import subprocess
import zipfile


def confirmed_null_blob(note_id,status,body):
    """Recognize this exact known server defect; never downgrade generic failures."""
    if status!=500 or not isinstance(body,bytes) or len(body)>65536:return False
    try:value=json.loads(body)
    except (ValueError,UnicodeError):return False
    return (isinstance(value,dict) and value.get('status')==500
            and value.get('message')==f"Cannot find content for noteId '{note_id}', blobId 'null'")


REMOTE = r'''
import concurrent.futures,hashlib,io,json,os,pathlib,sqlite3,sys,urllib.request,urllib.error,urllib.parse,zipfile
from datetime import datetime,timezone

def now():return datetime.now(timezone.utc).isoformat()
def sha(raw):return hashlib.sha256(raw).hexdigest()
try:
 settings={}
 home=pathlib.Path.home()/'.hermes'
 for line in (home/'.env').read_text().splitlines():
  if '=' in line and not line.lstrip().startswith('#'):
   k,v=line.split('=',1);settings[k.strip()]=v.strip().strip(chr(34)).strip(chr(39))
 token=os.environ.get('TRILIUM_ETAPI_TOKEN') or settings.get('TRILIUM_ETAPI_TOKEN')
 if not token:raise RuntimeError('CREDENTIAL_UNAVAILABLE')
 base=os.environ.get('TRILIUM_SYNC_ETAPI_BASE') or settings.get('TRILIUM_SYNC_ETAPI_BASE') or settings.get('TRILIUM_ETAPI_BASE') or 'http://127.0.0.1:8080/etapi'
 parsed=urllib.parse.urlsplit(base)
 if parsed.username or parsed.password or parsed.query or parsed.fragment:raise RuntimeError('ENDPOINT_INVALID')
 class SameOrigin(urllib.request.HTTPRedirectHandler):
  def redirect_request(self,req,fp,code,msg,headers,url):
   other=urllib.parse.urlsplit(url)
   if (other.scheme,other.netloc)!=(parsed.scheme,parsed.netloc):raise RuntimeError('REDIRECT_REFUSED')
   return super().redirect_request(req,fp,code,msg,headers,url)
 def get(path,raw=False,content_note_id=None):
  req=urllib.request.Request(base.rstrip('/')+path,headers={'Authorization':'Bearer '+token},method='GET')
  try:
   with urllib.request.build_opener(SameOrigin()).open(req,timeout=20) as response:
    body=response.read(16_000_001)
    if len(body)>16_000_000:raise RuntimeError('NOTE_TOO_LARGE')
    return body.decode('utf-8') if raw else json.loads(body)
  except urllib.error.HTTPError as exc:
   with exc:
    if exc.code==404:
     if content_note_id and RETAIN_UNAVAILABLE_CONTENT:return {'state':'unavailable','reason':'ETAPI_CONTENT_NOT_FOUND','http_status':404}
     return None
    if (content_note_id and RETAIN_UNAVAILABLE_CONTENT
        and confirmed_null_blob(content_note_id,exc.code,exc.read(65537))):
     return {'state':'unavailable','reason':'ETAPI_NULL_BLOB','http_status':500}
    raise RuntimeError('ETAPI_READ_FAILED') from None
 started=now();source=home/'memory_store.db'
 conn=sqlite3.connect(source.as_uri()+'?mode=ro',uri=True);conn.execute('PRAGMA query_only=ON');conn.execute('BEGIN')
 conn.execute('SELECT COUNT(*) FROM facts').fetchone()
 memory=sqlite3.connect(':memory:');conn.backup(memory)
 image=memory.serialize();original_hash=sha(image)
 # SQLite documents WAL serialized images require format bytes 18/19 = 1.
 normalized=image[:18]+bytes([1,1])+image[20:]
 counts={t:memory.execute('SELECT COUNT(*) FROM '+t).fetchone()[0] for t in ('facts','entities','entity_relations','fact_entities','note_map')}
 note_refs=[str(r[0]) for r in memory.execute('SELECT note_id FROM note_map')]
 integrity=memory.execute('PRAGMA integrity_check').fetchone()[0]
 if integrity!='ok':raise RuntimeError('SOURCE_INTEGRITY_FAILED')
 captured=now();conn.rollback();conn.close();memory.close()
 roots=ROOT_IDS
 if not roots:raise RuntimeError('EXPLICIT_ROOTS_REQUIRED')
 notes={};missing=set();todo=set(roots+note_refs)
 def read_note(note_id):
  metadata=get('/notes/'+urllib.parse.quote(note_id,safe=''))
  if metadata is None:return note_id,None
  if not isinstance(metadata,dict) or metadata.get('noteId')!=note_id:raise RuntimeError('NOTE_ID_MISMATCH')
  if metadata.get('type') in ('text','code','noteMap','relationMap','search','render'):
   content=get('/notes/'+urllib.parse.quote(note_id,safe='')+'/content',raw=True,content_note_id=note_id)
   if content is None:raise RuntimeError('NOTE_CONTENT_MISSING')
   if isinstance(content,dict):metadata['captureContent']=content
   else:metadata['content']=content
  return note_id,metadata
 with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
  while todo:
   batch=sorted(todo-set(notes)-missing);todo=set()
   if not batch:break
   for note_id,note in pool.map(read_note,batch):
    if note is None:
     if note_id in roots:raise RuntimeError('ROOT_MISSING')
     missing.add(note_id);continue
    notes[note_id]=note;todo.update(note.get('childNoteIds',[]))
   if len(notes)+len(todo)>10000:raise RuntimeError('NOTE_COUNT_LIMIT')
  def fingerprint(note):
   canonical=dict(note)
   for k in ('parentNoteIds','childNoteIds'):canonical[k]=sorted(canonical.get(k,[]))
   canonical['attributes']=sorted(canonical.get('attributes',[]),key=lambda a:json.dumps(a,sort_keys=True))
   return sha(json.dumps(canonical,sort_keys=True,ensure_ascii=False).encode())
  changed=[]
  for note_id,note in pool.map(read_note,sorted(notes)):
   if note is None or fingerprint(note)!=fingerprint(notes[note_id]):changed.append(note_id)
 if changed:raise RuntimeError('NOTES_CHANGED_DURING_CAPTURE')
 notes_bytes=json.dumps({'notes':list(notes.values())},ensure_ascii=False).encode()
 manifest={'source':'soul','capture_started_at':started,'database_snapshot_at':captured,'capture_finished_at':now(),
  'read_only_source':True,'remote_files_written':False,'database_integrity':integrity,'database_counts':counts,
  'serialized_image_sha256':original_hash,'standalone_database_sha256':sha(normalized),'sqlite_header_normalized':True,
  'notes_sha256':sha(notes_bytes),'notes_count':len(notes),'notes_double_read_unchanged':True,
  'missing_note_ids':sorted(missing),'root_note_ids':roots,'cross_system_atomic':False,
  'unavailable_content_retained':sum(n.get('captureContent',{}).get('state')=='unavailable' for n in notes.values()),
  'nontext_notes_without_content':sum('content' not in n for n in notes.values())}
 with zipfile.ZipFile(sys.stdout.buffer,'w',compression=zipfile.ZIP_DEFLATED) as archive:
  archive.writestr('source.db',normalized)
  archive.writestr('notes.json',notes_bytes)
  archive.writestr('manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2))
except BaseException:
 sys.stderr.write('READ_ONLY_CAPTURE_FAILED\n');sys.exit(2)
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host',required=True)
    parser.add_argument('--root-id',action='append',required=True,help='Reuse exact existing note IDs; no title search or creation')
    parser.add_argument('--output-dir',required=True,type=Path)
    parser.add_argument('--retain-unavailable-content',action='store_true',help='Explicitly preserve metadata for confirmed missing content for later review; never invent empty text')
    args=parser.parse_args()
    directory=args.output_dir.absolute();directory.mkdir(parents=True,exist_ok=True,mode=0o700)
    os.chmod(directory,0o700)
    target=directory/'snapshot.zip';partial=directory/'snapshot.zip.part'
    if target.exists():raise SystemExit('Snapshot already exists; verify and reuse it rather than recapture blindly.')
    code='import json\n'+inspect.getsource(confirmed_null_blob)+'\n'+REMOTE.replace('ROOT_IDS',repr(args.root_id)).replace('RETAIN_UNAVAILABLE_CONTENT',repr(args.retain_unavailable_content))
    fd=os.open(partial,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    try:
        with os.fdopen(fd,'wb') as out:
            run=subprocess.run(['ssh','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','UpdateHostKeys=no',
                '-o','ControlMaster=no','-o','ControlPath=none','-o','ConnectTimeout=10',args.host,'python3 -B -'],
                input=code.encode(),stdout=out,stderr=subprocess.PIPE,timeout=600)
            out.flush();os.fsync(out.fileno())
        if run.returncode:raise RuntimeError('Read-only capture failed; remote stderr suppressed to protect private data.')
        with zipfile.ZipFile(partial) as archive:
            if set(archive.namelist())!={'source.db','notes.json','manifest.json'} or archive.testzip():raise RuntimeError('Invalid capture archive')
            manifest=json.loads(archive.read('manifest.json'))
            for name,key in [('source.db','standalone_database_sha256'),('notes.json','notes_sha256')]:
                if hashlib.sha256(archive.read(name)).hexdigest()!=manifest[key]:raise RuntimeError('Capture hash mismatch')
        partial.rename(target)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    print(json.dumps({'archive':str(target),'bytes':target.stat().st_size,'database_counts':manifest['database_counts'],
        'notes':manifest['notes_count'],'missing_notes':len(manifest['missing_note_ids']),
        'unavailable_content_retained':manifest.get('unavailable_content_retained',0),
        'double_read_unchanged':manifest['notes_double_read_unchanged'],'cross_system_atomic':False},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
