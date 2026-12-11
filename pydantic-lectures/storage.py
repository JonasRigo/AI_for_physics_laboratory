"""Single-writer classroom jobs. Check the filesystem that owns the destination."""
from pathlib import Path
import json
import os
import subprocess

import h5py


def preflight(directory):
    directory = Path(directory).resolve()
    mount = json.loads(subprocess.check_output(
        ["findmnt", "-J", "-T", str(directory), "-o", "SOURCE,FSTYPE,OPTIONS"]
    ))["filesystems"][0]
    source = mount["source"].split("[")[0]
    options = Path("/proc/fs/ext4") / Path(source).name / "options"
    if mount["fstype"] == "ext4" and options.exists() and "noquota" in options.read_text().splitlines():
        quota = "kernel ext4 noquota (bytes and inodes)"
    elif mount["fstype"] == "tmpfs" and "quota" not in mount["options"]:
        quota = "tmpfs mount capacity and inode limit"
    else:
        # Quota-managed teaching sites can supply their scheduler's verified headroom.
        if os.environ.get("LECTURE_QUOTA_PATH") != str(directory):
            raise RuntimeError(f"Obtain current byte and inode quota headroom for {directory}; see README.")
        if int(os.environ["LECTURE_QUOTA_BYTES"]) < 64 << 20 or int(os.environ["LECTURE_QUOTA_FILES"]) < 8:
            raise RuntimeError("Insufficient quota headroom")
        quota = "site byte and file quota preflight"
    space = os.statvfs(directory)
    if space.f_bavail * space.f_frsize < 64 << 20 or space.f_favail < 8:
        raise RuntimeError("Reserve 64 MiB and eight inodes before launching")
    return quota


def open_job(path, mode="a"):
    path = Path(path)
    quota = preflight(path.parent)
    f = h5py.File(path, mode)
    f.attrs["quota_check"] = quota
    return f


def append(f, name, record):
    """Flush data before publishing its committed length. Recover trailing rows on retry."""
    if name not in f:
        f.create_dataset(name, (0,), maxshape=(None,), chunks=(8,), dtype=h5py.string_dtype())
    ds = f[name]
    n = int(ds.attrs.get("committed", 0))
    payload = json.dumps(record, ensure_ascii=False, allow_nan=False)
    if len(payload.encode()) > 256_000 or n >= 512 or f.id.get_filesize() > 48 << 20:
        raise ValueError("Classroom job storage bound reached")
    ds.resize(n + 1, axis=0)
    ds[n] = payload
    f.flush()
    ds.attrs["committed"] = n + 1
    f.flush()


def records(f, name):
    if name not in f:
        return []
    ds = f[name]
    return [json.loads(x) for x in ds[:int(ds.attrs.get("committed", 0))]]
