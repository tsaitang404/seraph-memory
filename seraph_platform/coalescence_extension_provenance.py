"""Bound complete declared version ancestry, without disclosing its rationale."""
from .core import digest,fail
from .trust import EvidenceTrust


def snapshot(store,scope,source,version):
 dependencies=set();lineage=EvidenceTrust(store).lineage(scope,source,version,_version_dependencies=dependencies);rows=[];used=0
 for sid,ver in sorted(dependencies):
  size=store.db.execute("SELECT coalesce(length(CAST(parents_json AS BLOB)),0)+coalesce(length(CAST(reason AS BLOB)),0)+coalesce(length(CAST(origin_ref AS BLOB)),0)+coalesce(length(CAST(origin_family AS BLOB)),0)+1000 FROM source_attestations WHERE scope_id=? AND source_id=? AND source_revision=? ORDER BY revision DESC LIMIT 1",(scope,sid,ver)).fetchone()
  used+=0 if size is None else size[0]
  if used>8*1024*1024:fail('EXTENSION_PROVENANCE_LIMIT','Complete declared source ancestry exceeds its metadata budget.')
  row=store.db.execute('SELECT * FROM source_attestations WHERE scope_id=? AND source_id=? AND source_revision=? ORDER BY revision DESC LIMIT 1',(scope,sid,ver)).fetchone()
  rows.append(dict(source_id=sid,source_revision=ver,attestation=None if row is None else dict(row)))
 return lineage,digest(dict(schema='seraph.extension-source-provenance/1',scope_id=scope,versions=rows))
