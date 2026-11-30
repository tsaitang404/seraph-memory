"""Controlled provenance for restoring an existing derived cache revision."""
import json
from .core import digest

SYSTEM='platform.cache-lineage/1'


def lookup(store,scope,source_id,source_revision):
    row=store.db.execute('''SELECT r.content FROM sources s JOIN source_revisions r
      ON r.source_id=s.id AND r.revision=s.current_revision
      WHERE s.scope_id=? AND s.system=? AND s.external_id=?''',(scope,SYSTEM,digest([source_id,source_revision]))).fetchone()
    return json.loads(row[0]) if row else None
