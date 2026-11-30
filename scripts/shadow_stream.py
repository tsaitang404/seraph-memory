"""Bounded binary receipt into an exclusive disposable user-cache directory."""
import hashlib,json,os,re,shutil,stat
from pathlib import Path

NAMES={'platform.db','platform.db.part','shadow-source.json','platform.db-wal','platform.db-shm','platform.db-journal'}


def cleanup_owned_copy(owned):
    directory=owned['directory']
    current=directory.lstat()
    if (directory.is_symlink() or directory.resolve()!=directory or (current.st_dev,current.st_ino)!=owned['identity']
            or current.st_uid!=os.getuid() or current.st_mode&0o077):raise ValueError('Disposable directory identity changed')
    entries=list(directory.iterdir());links={}
    for path in entries:
        info=path.lstat()
        if path.name not in NAMES or not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid():
            raise ValueError('Unknown disposable-directory contents; preserve for inspection')
        key=(info.st_dev,info.st_ino);links.setdefault(key,[]).append(info)
    if any(group[0].st_nlink!=len(group) for group in links.values()):raise ValueError('External hard link detected')
    shutil.rmtree(directory)


def receive_copy(stream,*,cache_root,expected_size,expected_sha256,context):
    root=Path(cache_root)
    if (not root.is_absolute() or root.resolve()!=root or not root.is_dir() or root.stat().st_uid!=os.getuid()
            or root.stat().st_mode&0o077 or type(expected_size) is not int or not 0<expected_size<=268435456
            or not isinstance(expected_sha256,str) or not re.fullmatch('[a-f0-9]{64}',expected_sha256)):
        raise ValueError('Private canonical cache and bounded expected digest required')
    if shutil.disk_usage(root).free<expected_size*2+20971520:raise ValueError('Insufficient scratch space')
    directory=root/'real-shadow';directory.mkdir(mode=0o700)
    info=directory.stat();owned={'directory':directory,'database':directory/'platform.db','identity':(info.st_dev,info.st_ino)}
    try:
        marker=directory/'shadow-source.json'
        fd=os.open(marker,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'w') as output:json.dump({'copy_only':True,'source_sha256':expected_sha256,'context':context},output)
        partial=directory/'platform.db.part';digest=hashlib.sha256();remaining=expected_size
        fd=os.open(partial,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'wb') as output:
            while remaining:
                chunk=stream.read(min(1048576,remaining))
                if not chunk or len(chunk)>remaining:raise ValueError('Truncated or invalid binary stream')
                output.write(chunk);digest.update(chunk);remaining-=len(chunk)
            if stream.read(1):raise ValueError('Unexpected trailing binary data')
            output.flush();os.fsync(output.fileno())
        if digest.hexdigest()!=expected_sha256:raise ValueError('Binary stream digest differs')
        os.link(partial,owned['database'],follow_symlinks=False);partial.unlink()
        return owned
    except BaseException:
        cleanup_owned_copy(owned)
        raise
