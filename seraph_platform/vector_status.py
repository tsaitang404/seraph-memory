"""Scoped physical vector coverage, explicitly separate from recall eligibility."""
from .models import ModelConfiguration


class VectorIndexStatus:
    def __init__(self,store):self.store=store

    def get(self,session,scope_id):
        with self.store.transaction(read_only=True):
            self.store._authorize(session,scope_id,'read')
            config=ModelConfiguration(self.store)._get(scope_id)
            dimensions=config['values']['embedding']['dimensions'] if config['values'] is not None else None
            generation=config['embedding_generation']
            total,current=self.store.db.execute('''SELECT COUNT(*),COALESCE(SUM(
                CASE WHEN embedding_generation=? THEN 1 ELSE 0 END),0)
                FROM assertion_vectors WHERE scope_id=?''',(generation,scope_id)).fetchone()
            layers={}
            for layer in ('L2','L3'):
                if layer=='L2':
                    heads='assertions h';key='h.id';version='h.current_revision';condition=''
                else:
                    heads='acceptances h';key='h.assertion_id';version='h.accepted_revision';condition=" AND h.status='accepted'"
                count,stored=self.store.db.execute('SELECT COUNT(*),COUNT(v.assertion_id) FROM '+heads+
                    ' LEFT JOIN assertion_vectors v ON v.scope_id=h.scope_id AND v.assertion_id='+key+
                    ' AND v.assertion_revision='+version+' AND v.embedding_generation=? AND v.dimensions=?'
                    ' WHERE h.scope_id=?'+condition,(generation,dimensions,scope_id)).fetchone()
                layers[layer]={'revision_heads':count,'stored_vectors':stored,'missing_vectors':count-stored}
            return {'schema':'seraph.vector-index-status/1','scope_id':scope_id,'read_only':True,'model_called':False,
                    'coverage_kind':'stored_revision_heads','recall_eligibility_checked':False,'vector_integrity_checked':False,
                    'configuration':{'configured':config['values'] is not None,'model_revision':config['revision'],
                                     'embedding_generation':generation,'dimensions':dimensions},
                    'storage':{'total_rows':total,'current_generation_rows':current,'other_generation_rows':total-current},
                    'layers':layers}
