"""Local persistent Seraph core. Importing this package never opens a database."""
__version__ = '0.3.0'

from .core import PlatformStore, PlatformError, Session
from .queue import JobQueue
from .hermes_instances import HermesInstances
from .hermes_migration import HermesInstanceMigration
from .memory_projection import HermesMemoryProjection

__all__ = ['PlatformStore', 'PlatformError', 'Session', 'JobQueue', 'HermesInstances', 'HermesInstanceMigration', 'HermesMemoryProjection']
