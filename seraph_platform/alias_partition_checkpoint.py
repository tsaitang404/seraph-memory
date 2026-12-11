"""Complete bounded protection for private alias partition compensation."""
from .core import fail, digest, encode
from contextlib import closing
from functools import lru_cache
from pathlib import Path
import sqlite3


@lru_cache(maxsize=1)
def _redirect_guards():
    with closing(sqlite3.connect(':memory:')) as db:
        db.executescript(Path(__file__).with_name('migration_v65.sql').read_text())
        return {name: sql for name, sql in db.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger' AND name LIKE 'entity_redirect_%'")}


def history_intact(store):
    return {r['name']: r['sql'] for r in store.db.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger' AND name LIKE 'entity_redirect_%'")} == _redirect_guards()


def capture(store, session, scope, *, arguments, member_ids, plans, checkpoint_schema='seraph.alias-partition-checkpoint/2'):
    if not store.db.in_transaction or store._transaction_token is None:
        fail('SPLIT_EXECUTION_CONTEXT', 'Capture alias protection in an authorized managed snapshot.')
    from .entity_split_checkpoint import capture_split_checkpoint
    from .split_preparation_checkpoint import capture as knowledge_capture
    from .entity_merge_scope import scope_reference_contract
    from .entity_merge_imports import import_reference_guard
    store._admin(session)
    store._authorize(session, scope, 'read')
    refs = [dict(decision_source_id=arguments['decision_source_id'])]
    seeds = [arguments['source_entity_id']] + [t['entity_id'] for t in arguments['targets']]
    if checkpoint_schema not in ('seraph.alias-partition-checkpoint/1','seraph.alias-partition-checkpoint/2','seraph.alias-partition-checkpoint/3'):
        fail('SPLIT_COMPENSATION_UNSUPPORTED','Unknown native alias checkpoint contract.')
    if checkpoint_schema.endswith('/3') != (arguments.get('preserve_notes') is True):
        fail('SPLIT_COMPENSATION_UNSUPPORTED','Explicit note preservation must match its complete checkpoint contract.')
    result = dict(schema=checkpoint_schema, scope_id=scope,
        redirect_history_intact=history_intact(store),
        current_knowledge=capture_split_checkpoint(store, session, scope, entity_ids=member_ids, support_reviews=refs,preserve_notes=checkpoint_schema.endswith('/3')),
        historical_knowledge=knowledge_capture(store, session, scope, plans=plans, entity_ids=seeds, protected_member_ids=member_ids,allow_empty=not plans),
        scope_contract=scope_reference_contract(store, scope), imported=import_reference_guard(store, scope))
    if checkpoint_schema.endswith('/1'):
        # Historical checkpoints retain their original conservative meaning.
        result['ordinary_nonoperation_frontier']=store.db.execute("SELECT coalesce(max(sequence),0) FROM read_mutation_events WHERE table_name<>'operations'").fetchone()[0]
    else:
        from .scope_mutation_tracking import capture as capture_scope
        result['scope_mutation_guard']=capture_scope(store,scope)
    if len(encode(result).encode()) > 1500000:
        fail('SPLIT_PLAN_LIMIT', 'Complete alias compensation checkpoint exceeds its storage budget.')
    return dict(result, fingerprint=digest(result))
