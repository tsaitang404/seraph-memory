"""Versioned host configuration. Stores credential references, never credentials."""
import json
import re
from .core import fail, text, revision, encode, digest
from .client import ClientError
from .privacy import credential_like
from .legacy_access import LegacyAccess
from .trilium_connector import TriliumConnector


class TriliumConnections:
    def __init__(self,store):self.store=store

    def _get(self,scope,instance):
        row=self.store.db.execute('SELECT r.* FROM trilium_connection_heads h JOIN trilium_connection_revisions r ON '
            'r.scope_id=h.scope_id AND r.instance_id=h.instance_id AND r.revision=h.revision WHERE h.scope_id=? AND h.instance_id=?',
            (scope,instance)).fetchone()
        if row is None:return {'instance_id':instance,'revision':0,'values':None}
        values=json.loads(row['config_json'])
        if digest(values)!=row['config_digest']:fail('TRILIUM_CONNECTION_INTEGRITY','Configuration digest differs.')
        return {'instance_id':instance,'revision':row['revision'],'values':values}

    def get(self,session,scope_id,*,instance_id):
        instance_id=text(instance_id,'instance_id')
        with self.store.transaction(read_only=True):
            self.store._authorize(session,scope_id,'read')
            return self._get(scope_id,instance_id)

    def configure(self,session,scope_id,*,instance_id,endpoint,credential_ref,expected_revision,
                  reason,operation_id,enabled=False,timeout=30,mode='read_only'):
        instance_id=text(instance_id,'instance_id');revision(expected_revision,zero=True)
        reason=text(reason,'reason',2000)
        if (type(enabled) is not bool or mode not in ('read_only','read_write') or not isinstance(credential_ref,str)
                or not re.fullmatch(r'secret://[A-Za-z0-9][A-Za-z0-9._/-]{0,127}',credential_ref)
                or credential_like(reason)):
            fail('INPUT_INVALID','Use boolean activation and a non-secret credential reference.')
        try:client=TriliumConnector(endpoint,instance_id,credential_ref,lambda _:None,timeout=timeout)
        except ClientError:fail('INPUT_INVALID','Invalid Trilium connection configuration.')
        values=dict(endpoint=endpoint,credential_ref=credential_ref,enabled=enabled,timeout=timeout,
                    mode=mode,binding_id=client.binding_id)
        payload=dict(instance_id=instance_id,values=values,expected_revision=expected_revision,reason=reason)
        with self.store.transaction():
            self.store._admin(session)
            def action():
                LegacyAccess(self.store)._batch(session,scope_id,instance_id)
                if self._get(scope_id,instance_id)['revision']!=expected_revision:fail('REVISION_CONFLICT','Connection changed.')
                rev=expected_revision+1
                self.store.db.execute('INSERT INTO trilium_connection_revisions VALUES (?,?,?,?,?,?,?,?,?)',
                    (scope_id,instance_id,rev,encode(values),digest(values),session.principal_id,operation_id,reason,self.store.clock()))
                self.store.db.execute('INSERT INTO trilium_connection_heads VALUES (?,?,?) ON CONFLICT(scope_id,instance_id) DO UPDATE SET revision=excluded.revision',
                    (scope_id,instance_id,rev))
                self.store._event(scope_id,'trilium_connection',instance_id,rev,'trilium.connection_changed',operation_id)
                return self._get(scope_id,instance_id)
            return self.store._command(session,scope_id,'write',operation_id,'trilium.configure',payload,action)

    def prepare(self,session,scope_id,*,instance_id,configuration_revision,mapping, mapping_id,
                expected_revision,operation_id,resolver,require_admin=False):
        revision(configuration_revision)
        if type(require_admin) is not bool:fail('INPUT_INVALID','Invalid host authority requirement.')
        # Preparing persists a plan. Refuse unauthorized/frozen callers before any I/O.
        with self.store.transaction():
            if require_admin:self.store._admin(session)
            self.store._authorize(session,scope_id,'write')
        configured=self.get(session,scope_id,instance_id=instance_id)
        if configured['revision']!=configuration_revision or not configured['values']['enabled']:
            fail('TRILIUM_CONNECTION_INACTIVE','Use the current enabled configuration.')
        values=configured['values']
        with self.store.transaction():
            current=mapping.get(session,scope_id,mapping_id=mapping_id)
            mapping._writable(scope_id,current,session=session,mapping_id=mapping_id)
            if current['instance_id']!=instance_id or current['revision']!=expected_revision:
                fail('REVISION_CONFLICT','Mapping changed.')
        client=TriliumConnector(values['endpoint'],instance_id,values['credential_ref'],resolver,timeout=values['timeout'])
        observed=client.observe(current['note_id'])
        with self.store.transaction():
            if require_admin:self.store._admin(session)
            self.store._authorize(session,scope_id,'write')
            if self._get(scope_id,instance_id)!=configured:
                fail('REVISION_CONFLICT','Connection changed during observation.')
            return mapping.prepare_html(session,scope_id,mapping_id=mapping_id,expected_revision=expected_revision,
                raw_content=observed.content,remote_revision=observed.blob_id,operation_id=operation_id)
