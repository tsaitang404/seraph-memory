import copy
import json
import re
import unittest
import uuid
from seraph_platform.client import ClientError
from seraph_platform.trilium_html import compose,decode,rewrite,rewrite_identity


class TriliumHTMLTests(unittest.TestCase):
    def setUp(self):
        self.entity,self.target,self.assertion = (str(uuid.uuid4()) for _ in range(3))
        self.document = {'schema':'seraph.trilium/1','entity_id':self.entity,
            'entity':{'name':'Synthetic host & <quoted>','type_key':'host','description':'First line\n中文 second\n'},
            'assertions':{self.assertion:{'status':'accepted','body':{'kind':'fact','text':'Uses resource with evidence',
                'subject_id':self.entity,'predicate':'uses','object_entity_id':self.target,'polarity':'positive',
                'qualifiers':{'region':'east','enabled':True},'episode_id':None,'valid_from':None,'valid_until':None}}}}
        self.manual = '<h2>人工补充</h2><p><strong>原样</strong> <a href="#root/otherNote">链接</a></p><figure class="image"><img src="api/attachments/fixture/image" /></figure>'

    def test_native_tables_roundtrip_typed_fields_newlines_and_manual_html(self):
        raw = compose(self.document,manual_html=self.manual)
        decoded = decode(raw)
        self.assertEqual(decoded.document,self.document)
        self.assertTrue(decoded.manual_html.endswith(self.manual))
        self.assertIn('&lt;quoted&gt;',raw)
        self.assertNotIn('<quoted>',raw)
        self.assertEqual(rewrite(raw,self.document),raw)

    def test_unmarked_editor_filler_is_not_silently_imported(self):
        raw = compose(self.document)
        raw = raw.replace('说明（JSON 文本）','说明')
        raw = re.sub(r'(<th>说明</th><td>).*?(</td>)',r'\1First line<br>中文 second<br>&nbsp;\2',raw)
        with self.assertRaises(ClientError) as caught:
            decode(raw)
        self.assertEqual(caught.exception.code, 'TRILIUM_HTML_AMBIGUOUS_TEXT')

    def test_explicit_json_text_is_typed_and_duplicate_labels_are_rejected(self):
        raw = compose(self.document)
        self.assertIn('说明（JSON 文本）',raw)
        self.assertEqual(decode(raw).document,self.document)
        for invalid in (
            raw.replace('说明（JSON 文本）','未知（JSON 文本）'),
            re.sub(r'(<th>说明（JSON 文本）</th><td>).*?(</td>)',r'\1<code>123</code>\2',raw),
            raw.replace('<th>名称</th>','<th>说明</th>',1)):
            with self.assertRaises(ClientError): decode(invalid)

    def test_link_identity_is_resolved_from_explicit_mapping_not_caption(self):
        raw = compose(self.document,entity_notes={self.target:{'note_id':'targetNote','label':'Friendly caption'}})
        with self.assertRaises(ClientError):
            decode(raw)
        parsed = decode(raw,note_entities={'targetNote':self.target})
        self.assertEqual(parsed.document,self.document)
        clone = raw.replace('#root/targetNote','#root/category/targetNote')
        self.assertEqual(decode(clone,note_entities={'targetNote':self.target}).document,self.document)
        wrong = raw.replace('#root/targetNote','#root/unknown')
        with self.assertRaises(ClientError):
            decode(wrong,note_entities={'targetNote':self.target})

    def test_changed_block_only_rewrite_preserves_other_formatting_and_manual_tables(self):
        raw = compose(self.document,manual_html=self.manual+'<table><tr><td>Private table</td></tr></table>')
        raw = raw.replace('Uses resource','<strong>Uses resource</strong>')
        changed = copy.deepcopy(self.document)
        changed['entity']['name'] = 'Renamed entity'
        rewritten = rewrite(raw,changed)
        self.assertIn('<strong>Uses resource</strong>',rewritten)
        self.assertTrue(rewritten.endswith(self.manual+'<table><tr><td>Private table</td></tr></table>'))
        self.assertEqual(decode(rewritten).document,changed)

    def test_editor_paragraphs_encoded_header_and_empty_nullable_cells(self):
        raw = compose(self.document)
        raw = raw.replace('Seraph 实体 · 1','Seraph&nbsp;实体 &middot; 1')
        raw = raw.replace('<td>host</td>','<td><p>host</p></td>')
        raw = raw.replace('<th>结束时间</th><td></td>','<th>结束时间</th><td><p>&nbsp;</p></td>')
        self.assertEqual(decode(raw).document,self.document)

    def test_duplicate_ids_missing_rows_and_unknown_markup_rejected(self):
        raw = compose(self.document)
        entity_table = raw[raw.index('<table>'):raw.index('</table>')+8]
        for invalid in (raw+entity_table,raw.replace('<th>极性</th>','<th>Unknown field</th>'),
                        raw.replace('Uses resource','<img src="fixture" />Uses resource'),
                        raw.replace('<table>','<table class="a" class="b">',1),
                        raw.replace('<table>','<table onclick="unsafe()">',1),raw.replace('</table>','',1)):
            with self.assertRaises(ClientError):
                decode(invalid)
        with self.assertRaises(ClientError) as caught:
            decode(self.manual)
        self.assertEqual(caught.exception.code,'TRILIUM_TEMPLATE_MISSING')

    def test_addition_is_outside_old_figure_and_removal_needs_review(self):
        raw = compose(self.document,manual_html=self.manual)
        changed = copy.deepcopy(self.document)
        changed['assertions'][str(uuid.uuid4())] = copy.deepcopy(changed['assertions'][self.assertion])
        result = rewrite(raw,changed)
        self.assertTrue(result.startswith(raw))
        self.assertEqual(decode(result).document,changed)
        self.assertEqual(decode(result).manual_html,decode(raw).manual_html)
        changed['assertions'] = {}
        with self.assertRaises(ClientError) as caught:
            rewrite(raw,changed)
        self.assertEqual(caught.exception.code,'TRILIUM_BLOCK_REMOVAL_REQUIRES_REVIEW')

    def test_json_boolean_to_number_is_a_real_typed_change(self):
        raw = compose(self.document)
        changed = copy.deepcopy(self.document)
        changed['assertions'][self.assertion]['body']['qualifiers']['enabled'] = 1
        result = decode(rewrite(raw,changed)).document
        self.assertEqual(json.dumps(result,sort_keys=True),json.dumps(changed,sort_keys=True))

    def test_explicit_identity_rewrite_preserves_interleaved_opaque_html_and_links(self):
        raw=compose(self.document,manual_html=self.manual)
        raw=raw.replace('</figure><figure', '</figure><p><a href="#root/manualNote">Between blocks</a></p><figure',1)
        target=copy.deepcopy(self.document);target['entity_id']=self.target
        target['entity']['name']='Reviewed canonical host'
        target['assertions'][self.assertion]['body']['subject_id']=self.target
        before=decode(raw);changed=rewrite_identity(raw,target,expected_entity_id=self.entity);after=decode(changed)
        self.assertEqual(after.document,target);self.assertEqual(after.manual_html,before.manual_html)
        self.assertTrue(changed.endswith(self.manual))
        with self.assertRaises(ClientError):rewrite(raw,target)
        with self.assertRaises(ClientError):rewrite_identity(raw,target,expected_entity_id=self.target)
        target['assertions']={}
        with self.assertRaises(ClientError) as error:rewrite_identity(raw,target,expected_entity_id=self.entity)
        self.assertEqual(error.exception.code,'TRILIUM_BLOCK_REMOVAL_REQUIRES_REVIEW')


if __name__ == '__main__':
    unittest.main()
