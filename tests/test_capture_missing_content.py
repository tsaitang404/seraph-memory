"""Capture defects stay explicit evidence, never silently become empty knowledge."""
import ast
import importlib.util
import inspect
import io
import json
from pathlib import Path
import unittest
import urllib.parse
import urllib.request
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('capture_migration',ROOT/'scripts/capture_migration_snapshot.py')
capture=importlib.util.module_from_spec(spec);spec.loader.exec_module(capture)


class MissingContentTests(unittest.TestCase):
    def test_only_exact_null_blob_is_recognized(self):
        error=json.dumps(dict(status=500,message="Cannot find content for noteId 'missing', blobId 'null'")).encode()
        self.assertTrue(capture.confirmed_null_blob('missing',500,error))
        for status,body,note in [(401,error,'missing'),(500,error,'other'),(500,b'bad json','missing'),
                                 (500,b'[]','missing'),(500,error+b' '*65537,'missing'),
                                 (500,json.dumps(dict(status=500,message='upstream timeout')).encode(),'missing')]:
            self.assertFalse(capture.confirmed_null_blob(note,status,body))

    def reader(self,content,kind='text'):
        # Execute the actual remote reader in isolation, without starting SSH/DB/network.
        tree=ast.parse(capture.REMOTE)
        body=next(n for n in tree.body if isinstance(n,ast.Try)).body
        node=next(n for n in body if isinstance(n,ast.FunctionDef) and n.name=='read_note')
        metadata=dict(noteId='missing',type=kind,parentNoteIds=['root'],attributes=[])
        def get(path,**kwargs):return dict(metadata) if path.endswith('/missing') else content
        namespace={'get':get,'urllib':urllib}
        exec(compile(ast.Module(body=[node],type_ignores=[]),'<actual-capture-reader>','exec'),namespace)
        return namespace['read_note']('missing')[1]

    def test_unavailable_retains_metadata_and_no_synthetic_text(self):
        status=dict(state='unavailable',reason='ETAPI_NULL_BLOB',http_status=500)
        note=self.reader(status)
        self.assertNotIn('content',note)
        self.assertEqual(note['captureContent'],status)
        self.assertEqual(note['parentNoteIds'],['root'])
        with self.assertRaisesRegex(RuntimeError,'NOTE_CONTENT_MISSING'):self.reader(None)

    def test_maps_and_valid_empty_text_are_preserved_as_content(self):
        for kind in ('text','code','noteMap','relationMap','search','render'):
            note=self.reader('',kind)
            self.assertEqual(note['content'],'')
            self.assertNotIn('captureContent',note)

    def test_actual_http_reader_keeps_generic_errors_fatal_and_policy_explicit(self):
        tree=ast.parse(capture.REMOTE)
        body=next(n for n in tree.body if isinstance(n,ast.Try)).body
        node=next(n for n in body if isinstance(n,ast.FunctionDef) and n.name=='get')
        error=json.dumps(dict(status=500,message="Cannot find content for noteId 'missing', blobId 'null'")).encode()
        for retain in (False,True):
            namespace=dict(urllib=urllib,base='http://127.0.0.1/etapi',token='synthetic-only',
                SameOrigin=object,json=json,RETAIN_UNAVAILABLE_CONTENT=retain,
                confirmed_null_blob=capture.confirmed_null_blob)
            exec(compile(ast.Module(body=[node],type_ignores=[]),'<actual-capture-http>','exec'),namespace)
            for status,raw in [(500,error),(500,b'private-error-detail'),(401,error),(404,b'')]:
                exc=urllib.error.HTTPError('http://127.0.0.1',status,'error',{},io.BytesIO(raw))
                with patch('urllib.request.build_opener') as opener:
                    opener.return_value.open.side_effect=exc
                    action=lambda:namespace['get']('/notes/missing/content',raw=True,content_note_id='missing')
                    if retain and (status==404 or (status==500 and raw==error)):
                        self.assertEqual(action()['state'],'unavailable')
                    elif status==404:self.assertIsNone(action())
                    else:
                        with self.assertRaisesRegex(RuntimeError,'^ETAPI_READ_FAILED$'):action()

    def test_composed_remote_program_compiles_with_explicit_policy(self):
        for retain in (False,True):
            code='import json\n'+inspect.getsource(capture.confirmed_null_blob)+'\n'+capture.REMOTE.replace('ROOT_IDS',repr(['existing'])).replace('RETAIN_UNAVAILABLE_CONTENT',repr(retain))
            compile(code,'<remote-capture>','exec')


if __name__=='__main__':unittest.main()
