"""Controlled provenance for restoring an existing derived cache revision."""
import json
from .core import digest

SYSTEM='platform.cache-lineage/1'


def lookup(store,scope,source_id,source_revision,*,_head_dependencies=None):
    selected='r.content' if _head_dependencies is None else 's.id,r.content'
    row=store.db.execute(f'''SELECT {selected} FROM sources s JOIN source_revisions r
      ON r.source_id=s.id AND r.revision=s.current_revision
      WHERE s.scope_id=? AND s.system=? AND s.external_id=?''',(scope,SYSTEM,digest([source_id,source_revision]))).fetchone()
    if row is None:return None
    if _head_dependencies is not None:
        _head_dependencies.add(row[0]);return json.loads(row[1])
    return json.loads(row[0])
