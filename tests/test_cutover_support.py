import importlib.util
from pathlib import Path
import sqlite3
import unittest

spec=importlib.util.spec_from_file_location('cutover_support',Path(__file__).resolve().parents[1]/'scripts/cutover_support.py')
helper=importlib.util.module_from_spec(spec);spec.loader.exec_module(helper)


class CutoverTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.addCleanup(self.db.close)
        self.db.executescript('''CREATE TABLE notes(noteId,title,isProtected,type,mime,blobId,isDeleted,dateCreated,dateModified,utcDateCreated,utcDateModified);
CREATE TABLE branches(branchId,noteId,parentNoteId,notePosition,isDeleted);
CREATE TABLE attributes(attributeId,noteId,type,name,value,position,utcDateModified,isDeleted,isInheritable);
CREATE TABLE blobs(blobId,content);''')
        for row in [('root','book',None),('a','text','blob'),('b','book',None),('missing','text',None)]:
            self.db.execute('INSERT INTO notes VALUES (?,?,0,?,?,?,0,?,?,?,?)',(row[0],row[0],row[1],'text/html',row[2],'d','d','u','u'))
        self.db.executemany('INSERT INTO branches VALUES (?,?,?,?,0)',[('ra','a','root',1),('rb','b','root',2),('ba','a','b',1),('am','missing','a',1)])
        self.db.execute('INSERT INTO blobs VALUES (?,?)',('blob','<p>Full original\r\ntext.</p>'))
        self.db.execute("INSERT INTO attributes VALUES ('attr','a','label','syncEntityKey','7',1,'u',0,1)")

    def test_clone_identity_full_html_attributes_and_missing_blob_preserved(self):
        data,missing=helper.export_trilium(self.db,['root'],['unavailable'])
        self.assertEqual(missing,['unavailable']);self.assertEqual(len(data['notes']),4)
        a=next(n for n in data['notes'] if n['noteId']=='a')
        self.assertEqual(a['parentNoteIds'],['b','root'])
        self.assertEqual(a['content'],'<p>Full original\r\ntext.</p>')
        self.assertTrue(a['attributes'][0]['isInheritable'])
        self.assertEqual(next(n for n in data['notes'] if n['noteId']=='missing')['captureContent']['state'],'unavailable')
        self.assertEqual(helper.export_trilium(self.db,['root'],['unavailable']),(data,missing))

    def test_protected_unknown_binary_and_missing_roots_fail_closed(self):
        for sql in ("UPDATE notes SET isProtected=1 WHERE noteId='a'","UPDATE notes SET type='image' WHERE noteId='a'"):
            self.db.execute(sql)
            with self.assertRaises(ValueError):helper.export_trilium(self.db,['root'])
            self.db.execute("UPDATE notes SET isProtected=0,type='text' WHERE noteId='a'")
        with self.assertRaises(ValueError):helper.export_trilium(self.db,['not-found'])

    def test_inherited_template_attributes_preserve_owners_and_deduplicate_clones(self):
        self.db.execute("INSERT INTO notes VALUES ('t','Template',0,'book','',NULL,0,'d','d','u','u')")
        self.db.executemany('INSERT INTO attributes VALUES (?,?,?,?,?,?,?,0,?)',[
            ('root-hook','root','relation','runOnNoteContentChange','handler',1,'u',1),
            ('template-link','a','relation','template','t',2,'u',0),
            ('template-field','t','label','kind','service',1,'u',1),
            ('template-only','t','label','template','',2,'u',1)])
        data,_=helper.export_trilium(self.db,['root'])
        a=next(n for n in data['notes'] if n['noteId']=='a')
        ids=[x['attributeId'] for x in a['attributes']]
        self.assertEqual(ids.count('root-hook'),1);self.assertIn('template-field',ids)
        self.assertNotIn('template-only',ids)
        child=next(n for n in data['notes'] if n['noteId']=='missing')
        self.assertIn('template-field',[x['attributeId'] for x in child['attributes']])

    def test_profile_patch_preserves_comments_secrets_and_roundtrip(self):
        original='# untouched\nmodel: fixture\nplugins:\n  seraph:\n    llm_extract: true\n  another:\n    token: synthetic-value\nlast: true\n'
        platform={'endpoint':'http://127.0.0.1:8787','scope_id':'fixture','archive_sessions':True}
        updated=helper.patch_profile(original,platform)
        self.assertTrue(updated.startswith('# untouched\n'))
        self.assertIn('  another:\n    token: synthetic-value\nlast: true\n',updated)
        self.assertEqual(helper.patch_profile(updated,platform),updated)
        self.assertEqual(helper.patch_profile(updated,None),original)
        self.assertEqual(helper.patch_profile(original,None),original)
