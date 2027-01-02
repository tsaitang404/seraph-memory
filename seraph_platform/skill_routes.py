"""Opt-in filesystem routing for existing Hermes skill document bindings."""
import os
import re
import stat
from pathlib import Path
from typing import NoReturn

from .config_sync import HermesFiles, validate_path
from .core import PlatformError
from .models import strict_json

_METADATA_LIMIT = 1024 * 1024
_SKILL_NAME = re.compile(r'[a-z0-9][a-z0-9_-]{0,63}')


def _reject() -> NoReturn:
    # Neither path names nor metadata contents belong in worker diagnostics.
    raise PlatformError('PLUGIN_SKILL_ROUTE',
                        'Review the explicit skill binding and local library registration.') from None


def _directory(path: Path, *, private=False):
    info = path.lstat()
    unsafe_mode = 0o077 if private else 0o022
    if (not path.is_absolute() or path.resolve() != path or not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid() or info.st_mode & unsafe_mode):
        _reject()


def _metadata(path: Path, *, private):
    if not path.is_absolute() or path.resolve() != path:
        _reject()
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(fd)
        unsafe_mode = 0o077 if private else 0o022
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                or info.st_mode & unsafe_mode or info.st_size > _METADATA_LIMIT):
            _reject()
        data = stream.read(_METADATA_LIMIT + 1)
        current = path.lstat()
        if (len(data) != info.st_size or not os.path.samestat(current, info)
                or current.st_ctime_ns != info.st_ctime_ns or current.st_mtime_ns != info.st_mtime_ns):
            _reject()
    value = strict_json(data.decode('utf-8'))
    if not isinstance(value, dict):
        _reject()
    return value


class RoutedSkills(HermesFiles):
    """Use the original file lock and CAS operations on the canonical file."""

    def __init__(self, files, root, routes):
        super().__init__(files.home, lock=files.lock)
        self._root = root
        self._routes = routes

    def path(self, relative):
        validate_path(relative)
        name = self._routes.get(relative)
        if name is None:
            return super().path(relative)
        try:
            old = super().path(relative)
            try:
                old.lstat()
            except FileNotFoundError:
                pass
            else:
                _reject()

            _directory(self._root, private=True)
            registry = _metadata(self._root / 'library.json', private=False)
            skills = registry.get('skills')
            if registry.get('skillRouter') is not True or not isinstance(skills, list):
                _reject()
            matches = [skill for skill in skills if isinstance(skill, dict) and skill.get('name') == name]
            if len(matches) != 1 or matches[0].get('agents') != ['hermes']:
                _reject()
            origin = str(old.parent)
            if matches[0].get('home') != {'dir': origin, 'entries': [{'agent': 'hermes', 'path': origin}]}:
                _reject()

            library = self._root / 'library'
            skill_dir = library / 'skills' / name
            for directory in (library, skill_dir.parent, skill_dir):
                _directory(directory)
            target = skill_dir / 'SKILL.md'
            if not stat.S_ISREG(target.lstat().st_mode) or target.resolve() != target:
                _reject()
            return target
        except PlatformError as error:
            if error.code != 'PLUGIN_FILE_PATH':
                raise
            _reject()
        except (OSError, ValueError, RuntimeError):
            _reject()


def routed_files(files, manifest, store, session, scope, profile, instance):
    """Load a private host allowlist and match each route to the existing binding."""
    try:
        if type(files) is not HermesFiles:
            _reject()
        config = _metadata(Path(manifest), private=True)
        root = config.pop('root', None)
        documents = config.pop('documents', None)
        expected = dict(schema='seraph.magpie-skills/1', home=str(files.home), profile_id=profile,
                        scope_id=scope, instance_id=instance)
        if (config != expected or not isinstance(root, str) or not isinstance(documents, dict)
                or not 1 <= len(documents) <= 256):
            _reject()
        root = Path(root)
        _directory(root, private=True)
        if root.is_relative_to(files.home) or files.home.is_relative_to(root):
            _reject()
    except (OSError, ValueError, TypeError, RuntimeError):
        _reject()

    routes = {}
    with store.transaction(read_only=True):
        store._admin(session)
        store._authorize(session, scope, 'work')
        store._authorize(session, scope, 'read')
        for relative, binding in documents.items():
            try:
                validate_path(relative)
            except PlatformError:
                _reject()
            path = Path(relative)
            name = path.parent.name
            if path.parts[0] != 'skills' or not _SKILL_NAME.fullmatch(name) or name in routes.values():
                _reject()
            row = store.db.execute('''SELECT id, note_id FROM plugin_documents
                WHERE scope_id=? AND plugin_id='hermes' AND profile_id=? AND instance_id IS ?
                AND relative_path=? AND cache_id IS NULL''', (scope, profile, instance, relative)).fetchone()
            if row is None or binding != {'document_id': row['id'], 'note_id': row['note_id']}:
                _reject()
            routes[relative] = name
    return RoutedSkills(files, root, routes)
