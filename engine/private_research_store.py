"""Private POSIX storage guard; never publish research files."""
import os, stat, json, tempfile, datetime as dt
from pathlib import Path

def private_root(root):
    p=Path(root).absolute()
    if p.exists() and p.is_symlink(): raise ValueError('symlink storage root')
    p.mkdir(mode=0o700,parents=True,exist_ok=True)
    st=p.stat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode & 0o077:
        raise ValueError('research root must be owned by runner and mode 0700')
    return p

def record_failure(root, error):
    root=private_root(root)
    directory=root/'failures'; directory.mkdir(mode=0o700,exist_ok=True)
    fd,name=tempfile.mkstemp(prefix='attempt-',suffix='.json',dir=directory)
    with os.fdopen(fd,'w') as f:
        json.dump({'status':'MISSED_OR_BLOCKED','utc':dt.datetime.now(dt.timezone.utc).isoformat(),'error_type':type(error).__name__},f)
        f.flush(); os.fsync(f.fileno())

def retain_inputs(root, paths, hashes):
    """Content-addressed source copies; exclusive publication, no overwrite."""
    import hashlib, shutil
    root=private_root(root)
    blobs=root/'inputs'; blobs.mkdir(mode=0o700,exist_ok=True)
    if blobs.is_symlink(): raise ValueError('symlink input directory')
    for name,p in paths.items():
        digest=hashes[name]; target=blobs/digest
        if target.exists():
            if target.is_symlink() or hashlib.sha256(target.read_bytes()).hexdigest()!=digest:
                raise ValueError('existing input blob damaged')
            continue
        fd,tmp=tempfile.mkstemp(dir=blobs,prefix='.stage-')
        try:
            with os.fdopen(fd,'wb') as f, Path(p).open('rb') as src:
                shutil.copyfileobj(src,f); f.flush(); os.fsync(f.fileno())
            if hashlib.sha256(Path(tmp).read_bytes()).hexdigest()!=digest: raise ValueError('input changed')
            try: os.link(tmp,target)
            except FileExistsError:
                if hashlib.sha256(target.read_bytes()).hexdigest()!=digest: raise ValueError('concurrent blob mismatch')
        finally: Path(tmp).unlink(missing_ok=True)
    fd=os.open(blobs,os.O_RDONLY); os.fsync(fd); os.close(fd)
