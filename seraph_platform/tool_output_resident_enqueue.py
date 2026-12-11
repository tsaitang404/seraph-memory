"""Resident enqueue receipts describe scheduled local work, never generated text."""

NAME='resident_summary_enqueue'


def schemas(obj):
    return {NAME:obj({'job_id':{'type':'string','minLength':1},'generation':{'type':'integer','minimum':1},
        'state':{'type':'string','enum':['queued']},'model_called':{'type':'boolean','enum':[False]},
        'host_files_changed':{'type':'boolean','enum':[False]}})}
