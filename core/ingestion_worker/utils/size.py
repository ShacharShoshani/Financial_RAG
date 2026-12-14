from pathlib import Path

BYTES_PER_MB = 1024**2
BYTES_PER_GB = 1024**3


def directory_size_bytes(path: Path) -> int:
    """Total size of the regular files under `path`, in bytes. 0 if it doesn't exist."""
    if not path.is_dir():
        return 0
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file() and not f.is_symlink())


def format_size(num_bytes: int) -> str:
    """Format a byte count in both GB and MB (binary units), e.g. '1.50 GB (1,536.00 MB)'."""
    return f"{num_bytes / BYTES_PER_GB:,.2f} GB ({num_bytes / BYTES_PER_MB:,.2f} MB)"
