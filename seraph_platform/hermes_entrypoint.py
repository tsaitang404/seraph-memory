"""Explicit remote-provider registration; not installed into an Agent automatically."""
import hashlib
import json
from pathlib import Path
from .client import PlatformClient, ClientError
from .delivery import SessionDelivery
from .hermes_adapter import provider_class
from .worker import load_secret_map


def register(ctx, config=None):
    """Hermes register(ctx) contract, under the existing seraph provider identity.

    Config contains only metadata and an explicit private credential-file path.
    Caller/profile selection is owned by Hermes; never search for another token.
    """
    from hermes_constants import get_hermes_home
    home = Path(get_hermes_home()).resolve()
    if config is None:
        from hermes_cli.config import load_config_readonly
        try:
            config = load_config_readonly().get('plugins',{}).get('seraph',{}).get('platform')
        except Exception:
            raise ClientError('CLIENT_CONFIGURATION') from None
    required = {'endpoint','scope_id','credential_ref','credential_file','archive_sessions'}
    optional = {'delivery_path','producer_id','timeout','replay_limit','file_bindings','legacy_instance_id','legacy_retrieval_mode','context_prefetch','context_budget_chars'}
    if (not isinstance(config,dict) or not required <= set(config)
            or set(config) - required - optional or type(config['archive_sessions']) is not bool
            or type(config.get('context_prefetch',False)) is not bool
            or type(config.get('context_budget_chars',4000)) is not int or not 64<=config.get('context_budget_chars',4000)<=100000
            or type(config.get('replay_limit',20)) is not int or not 1 <= config.get('replay_limit',20) <= 100):
        raise ClientError('CLIENT_CONFIGURATION')
    config = dict(config)
    for key in ('credential_file','delivery_path'):
        if key in config and (not isinstance(config[key],str) or not Path(config[key]).is_absolute()):
            raise ClientError('CLIENT_CONFIGURATION')
    if config['archive_sessions'] and (not config.get('delivery_path') or not config.get('producer_id')):
        raise ClientError('CLIENT_CONFIGURATION')
    if not config['archive_sessions'] and ('delivery_path' in config or 'producer_id' in config):
        raise ClientError('CLIENT_CONFIGURATION')
    bindings = config.get('file_bindings',{})
    if not isinstance(bindings,dict) or set(bindings)-{'memory','user'}:
        raise ClientError('CLIENT_CONFIGURATION')
    for value in bindings.values():
        if (not isinstance(value,dict) or not {'cache_id','state_path'} <= set(value)
                or set(value)-{'cache_id','state_path','initial_hash','initial_revision'}
                or ('initial_hash' in value) != ('initial_revision' in value)
                or not isinstance(value['cache_id'],str) or not value['cache_id']
                or not isinstance(value['state_path'],str) or not Path(value['state_path']).is_absolute()):
            raise ClientError('CLIENT_CONFIGURATION')
    # Detach nested caller configuration before retaining it in provider closures.
    bindings = json.loads(json.dumps(bindings))

    def resolve(reference):
        # Reread only the configured file so an explicit credential rotation needn't
        # restart the process. A failed read never falls back to a previous token.
        return load_secret_map(config['credential_file'])[reference]

    client = PlatformClient(config['endpoint'],config['scope_id'],config['credential_ref'],resolve,
                            timeout=config.get('timeout',30))
    base = provider_class()

    class ConfiguredProvider(base):
        def __init__(self):
            super().__init__(client,archive_sessions=config['archive_sessions'],producer_id=config.get('producer_id'),
                legacy_instance_id=config.get('legacy_instance_id'),legacy_retrieval_mode=config.get('legacy_retrieval_mode','native-structural'),context_prefetch=config.get('context_prefetch',False),context_budget_chars=config.get('context_budget_chars',4000))
            self._owned_delivery = None
            self._closed = False
            self._recovery_status = None
            self._files_initialized = False

        def initialize(self, session_id, **kwargs):
            if self._closed:
                raise ClientError('CLIENT_CLOSED')
            if Path(kwargs.get('hermes_home',home)).resolve() != home:
                raise ClientError('CLIENT_PROFILE_MISMATCH')
            super().initialize(session_id,**kwargs)
            if config['archive_sessions'] and self._owned_delivery is None:
                try:
                    queue = SessionDelivery(config['delivery_path'],client)
                    self._owned_delivery = self._delivery = queue
                    # Bounded, explicit startup recovery; failures stay in the queue.
                    self._recovery_status = queue.retry_pending(limit=config.get('replay_limit',20))
                except Exception:
                    if self._owned_delivery is not None:
                        self._owned_delivery.close()
                        self._owned_delivery = self._delivery = None
                    self._schemas = None
                    self._names = {}
                    raise
            if bindings and not self._files_initialized:
                try:
                    from tools.memory_tool_store import MemoryStore
                    from .file_bridge import CacheFileBridge
                    bridges = {}
                    for target,value in bindings.items():
                        bridge = CacheFileBridge(client,cache_id=value['cache_id'],
                            path=home/'memories'/('USER.md' if target=='user' else 'MEMORY.md'),
                            state_path=value['state_path'],lock=MemoryStore._file_lock)
                        try:
                            bridge.baseline()
                        except ClientError as exc:
                            if exc.code != 'FILE_UNBOUND' or 'initial_hash' not in value:
                                raise
                            bridge.bind(expected_local_hash=value['initial_hash'],expected_revision=value['initial_revision'])
                        bridges[target] = bridge
                    self._file_bridges = bridges
                    self._files_initialized = True
                except Exception as exc:
                    self._schemas = None
                    self._names = {}
                    if isinstance(exc,ClientError):
                        raise
                    raise ClientError('CLIENT_FILE_CONFIGURATION') from None

        def identity_signature(self):
            return {'seraph_binding':client.binding_id,
                    'seraph_producer':hashlib.sha256(str(config.get('producer_id','')).encode()).hexdigest(),
                    'seraph_configuration':hashlib.sha256(str([
                        config['credential_file'],config.get('delivery_path'),config['archive_sessions'],
                        config.get('legacy_instance_id'),config.get('legacy_retrieval_mode','native-structural'),
                        json.dumps(bindings,sort_keys=True)]+(['context-prefetch/v1',config.get('context_budget_chars',4000)] if config.get('context_prefetch',False) else [])).encode()).hexdigest()}

        def recovery_status(self):
            return None if self._recovery_status is None else dict(self._recovery_status)

        def shutdown(self):
            if self._owned_delivery is not None:
                self._owned_delivery.close()
                self._owned_delivery = self._delivery = None
            self._schemas = None
            self._file_bridges = {}
            self._closed = True

    provider = ConfiguredProvider()
    ctx.register_memory_provider(provider)
