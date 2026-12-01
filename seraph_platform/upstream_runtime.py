"""Explicit existing-client web configuration. Loading never contacts a provider."""
import os,re,stat
from pathlib import Path
from .core import Session,encode
from .models import strict_json
from .gateway import Gateway
from .upstream_oauth import UpstreamOAuthClient,scopes,origin


def prepare_providers(service,path,*,owner_principal_id,resolve_secret=None):
    """Validate the entire reviewed mapping before opening any private vault.

    No registration, discovery, token lookup, gateway write or route activation.
    Client secret references are resolved only when an owner submits a code.
    """
    path=Path(path).absolute()
    parent=path.parent.stat()
    if path.parent.resolve()!=path.parent or parent.st_uid not in (os.getuid(),0) or parent.st_mode&0o022:raise ValueError('Use a direct protected configuration directory')
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as source:
        before=os.fstat(source.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_uid not in (os.getuid(),0) or before.st_mode&0o077 or before.st_nlink!=1 or before.st_size>65536:raise ValueError('Use an owned private bounded configuration file')
        raw=source.read(65537);after=os.fstat(source.fileno())
        if len(raw)>65536 or (before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns)!=(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns):raise ValueError('Configuration changed during read')
    data=strict_json(raw.decode('utf-8'))
    if type(data) is not dict or set(data)!={'format','providers'} or data['format']!='seraph-upstream-web/1' or type(data['providers']) is not list or not 1<=len(data['providers'])<=50:raise ValueError('Use a bounded existing-provider configuration')
    owner=Session(owner_principal_id);gateway=Gateway(service.store);providers={};references={}
    with service.store.transaction():
        workspace=service.store._admin(owner)['workspace_id']
        for item in data['providers']:
            required={'scope_id','upstream_id','resource','issuer','client_id','client_auth','requested_scopes','approved_origins','metadata'}
            if type(item) is not dict or not required<=set(item) or set(item)-required-{'client_secret_ref'}:raise ValueError('Use explicit existing provider fields only')
            if any(not isinstance(item[k],str) or not item[k] for k in ('scope_id','upstream_id','resource','issuer','client_id','client_auth')):raise ValueError('Use existing provider identifiers')
            key=(item['scope_id'],item['upstream_id'])
            if key in providers:raise ValueError('Do not duplicate a provider mapping')
            rights=scopes(item['requested_scopes'])
            if type(item['approved_origins']) is not list or len(item['approved_origins'])>8 or not all(isinstance(v,str) for v in item['approved_origins']):raise ValueError('Use bounded reviewed origins')
            if any(origin(v)!=v for v in item['approved_origins']):raise ValueError('Use exact reviewed HTTPS origins')
            secret_ref=item.get('client_secret_ref')
            if item['client_auth']=='none':
                if secret_ref is not None:raise ValueError('Public clients do not use secrets')
                secret=None
            else:
                if not isinstance(secret_ref,str) or not re.fullmatch(r'secret://[A-Za-z0-9][A-Za-z0-9/_-]{0,120}',secret_ref) or not callable(resolve_secret):raise ValueError('Use an existing private client credential reference')
                secret=lambda ref=secret_ref:resolve_secret(ref)
            service.store._authorize(owner,key[0],'write')
            gateway.plugins.require(owner,key[0],'gateway','upstreams.configure')
            current=gateway.get(owner,key[0],upstream_id=key[1]);config=current['config']
            scope=service.store.db.execute('SELECT workspace_id FROM scopes WHERE id=?',(key[0],)).fetchone()
            if scope['workspace_id']!=workspace or config['auth']!='bearer' or config['endpoint']!=item['resource']:raise ValueError('Reuse an existing bearer upstream in the owner workspace')
            client=UpstreamOAuthClient(item['resource'],item['issuer'],client_id=item['client_id'],client_auth=item['client_auth'],resolve_client_secret=secret,approved_origins=item['approved_origins'])
            client.use_metadata(item['metadata'])
            binding=encode({'client':client.binding(),'metadata':client.metadata,'scopes':rights,'client_secret_ref':secret_ref})
            previous=references.setdefault(config['credential_ref'],binding)
            if previous!=binding:raise ValueError('A shared reference must use one reviewed provider identity')
            providers[key]=(client,rights)
    return providers


def add_host_arguments(parser):
    parser.add_argument('--upstream-oauth-config',type=Path,help='Explicit private existing-provider configuration; never activates routes on startup')
    parser.add_argument('--upstream-oauth-vault',type=Path,help='Original private local upstream OAuth vault')
    parser.add_argument('--upstream-oauth-owner',help='Original existing workspace administrator')


def open_host_vault(service,args,*,resolve_secret=None):
    from .upstream_vault import UpstreamVault
    settings=(args.upstream_oauth_config,args.upstream_oauth_vault,args.upstream_oauth_owner)
    if not any(settings):return None,None
    if not all(settings):raise ValueError('Use the complete explicit existing-provider configuration')
    providers=prepare_providers(service,args.upstream_oauth_config,owner_principal_id=args.upstream_oauth_owner,resolve_secret=resolve_secret)
    vault=UpstreamVault(args.upstream_oauth_vault,service.store,owner_principal_id=args.upstream_oauth_owner)
    return vault,providers
