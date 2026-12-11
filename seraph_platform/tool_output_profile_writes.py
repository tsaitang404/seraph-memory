"""Profile mutations are scoped configuration receipts, never host delivery proof."""
NAMES=frozenset({'profile_preset_create','profile_preset_edit','profile_file_create','profile_file_edit','profile_selection_set'})


def schemas(obj):
    key={'type':'string','minLength':1};rev={'type':'integer','minimum':1}
    preset=obj({'preset_id':key,'revision':rev})
    file=obj({'file_id':key,'revision':rev,'preset_revision':{'type':'integer','minimum':2}})
    return {'profile_preset_create':obj({'preset_id':key,'revision':rev,'copied_files':{'type':'integer','minimum':0}}),
        'profile_preset_edit':preset,'profile_file_create':file,'profile_file_edit':file,
        'profile_selection_set':obj({'preset_id':key,'revision':rev,'host_files_changed':{'type':'boolean','enum':[False]}})}


def consistent(name,value,arguments):
    if name in ('profile_preset_create','profile_file_create'):
        if value['revision']!=1:return False
        return name!='profile_preset_create' or arguments is None or arguments.get('copy_from') is not None or value['copied_files']==0
    if arguments is None:return True
    key='file_id' if name=='profile_file_edit' else 'preset_id'
    return value[key]==arguments[key] and value['revision']==arguments['expected_revision']+1
