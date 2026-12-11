"""Scoped indexed stored-parent references, explicitly not verified lineage."""
from pathlib import Path
from .core import fail,text
from .adjustment_views import META


def expression(path):
 return "CASE WHEN length(CAST(payload_json AS BLOB))<=262144 THEN CASE WHEN json_valid(payload_json) THEN CASE WHEN json_type(payload_json,'"+path+"')='text' THEN json_extract(payload_json,'"+path+"') END END END"


LINKS={
 'plan':('knowledge.adjust-plan','knowledge.adjust-assess','assessment','adjustment_assessment_parent',expression('$.binding.job_id')),
 'assessment':('knowledge.adjust-assess','knowledge.adjust-execute','execution','adjustment_execution_parent',expression('$.assessment_job_id')),
}


ENTITY_LINK=('knowledge.adjust-assess','knowledge.adjust-entity','entity_execution','adjustment_entity_parent',expression('$.assessment_job_id'))
COMPOSITE_LINK=('knowledge.adjust-assess','knowledge.adjust-composite','composite_execution','adjustment_composite_parent',expression('$.assessment_job_id'))
KNOWLEDGE_LINK=('knowledge.adjust-assess','knowledge.adjust-revision','knowledge_execution','adjustment_knowledge_parent',expression('$.assessment_job_id'))

def entity_statement():
 root_kind,child_kind,phase,index,expr=ENTITY_LINK
 return f"SELECT {META},json_extract(payload_json,'$.schema') AS format_name,result_json IS NOT NULL AS present FROM jobs INDEXED BY {index} WHERE scope_id=? AND kind='{child_kind}' AND ({expr})=? AND id>? ORDER BY id LIMIT ?"

def composite_statement():
 root_kind,child_kind,phase,index,expr=COMPOSITE_LINK
 return f"SELECT {META},json_extract(payload_json,'$.schema') AS format_name,result_json IS NOT NULL AS present FROM jobs INDEXED BY {index} WHERE scope_id=? AND kind='{child_kind}' AND ({expr})=? AND id>? ORDER BY id LIMIT ?"

def knowledge_statement():
 root_kind,child_kind,phase,index,expr=KNOWLEDGE_LINK
 return f"SELECT {META},json_extract(payload_json,'$.schema') AS format_name,result_json IS NOT NULL AS present FROM jobs INDEXED BY {index} WHERE scope_id=? AND kind='{child_kind}' AND ({expr})=? AND id>? ORDER BY id LIMIT ?"

def verify_schema(store):
 for parent_kind,child_kind,phase,index,expr in (*LINKS.values(),ENTITY_LINK,COMPOSITE_LINK,KNOWLEDGE_LINK):
  expected=f'CREATE INDEX {index} ON jobs(scope_id,{expr},id) WHERE kind=\'{child_kind}\''
  row=store.db.execute("SELECT sql FROM sqlite_master WHERE type='index' AND name=?",(index,)).fetchone()
  if not row or row[0]!=expected:fail('SCHEMA_VERSION','Native adjustment parent reference index is missing or incompatible.')


def statement(parent_kind):
 root_kind,child_kind,phase,index,expr=LINKS[parent_kind]
 return f"SELECT {META},json_extract(payload_json,'$.schema') AS format_name,result_json IS NOT NULL AS present FROM jobs INDEXED BY {index} WHERE scope_id=? AND kind='{child_kind}' AND ({expr})=? AND id>? ORDER BY id LIMIT ?"


class AdjustmentLinks:
 def __init__(self,store):self.store=store
 def list(self,session,scope_id,*,parent_kind,parent_job_id,after=None,limit=25):
  if parent_kind not in LINKS:fail('INPUT_INVALID','Select a plan or assessment parent task.')
  if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','List 1 to 100 stored task references.')
  parent_job_id=text(parent_job_id,'parent_job_id');after=text(after,'after') if after is not None else ''
  root_kind,child_kind,phase,index,expr=LINKS[parent_kind]
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read')
   if not self.store.db.execute('SELECT 1 FROM jobs WHERE scope_id=? AND id=? AND kind=?',(scope_id,parent_job_id,root_kind)).fetchone():fail('NOT_FOUND','Parent task is unavailable in this scope.')
   rows=self.store.db.execute(statement(parent_kind),(scope_id,parent_job_id,after,limit+1)).fetchall()
   prefix='seraph.adjustment-assessment-task/' if phase=='assessment' else 'seraph.adjustment-execution-task/'
   formats={prefix+str(i) for i in range(1,3 if phase=='assessment' else 5)}
   items=[]
   for row in rows[:limit]:
    value={k:row[k] for k in META.split(',') if k!='completion_digest'}
    value.update(format=row['format_name'] if row['format_name'] in formats else None,stored_result_present=bool(row['present']));items.append(value)
   return dict(schema='seraph.adjustment-children/1',scope_id=scope_id,parent_kind=parent_kind,parent_job_id=parent_job_id,child_phase=phase,items=items,has_more=len(rows)>limit,next_after=rows[limit-1]['id'] if len(rows)>limit else None,ordering='id_ascending',relation='stored_parent_reference',relation_verified=False,current_inputs_checked=False,complete_graph_proven=False,coverage='bounded_valid_json_text_references',excluded_payloads='oversized_invalid_or_nontext_references',read_only=True,automatic_write_authorized=False)
