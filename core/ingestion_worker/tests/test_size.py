from utils import directory_size_bytes, format_size


def test_directory_size_sums_nested_files(tmp_path):
    (tmp_path / "a.bin").write_bytes(b"x" * 10)
    (tmp_path / "nested").mkdir()
    (tmp_path / "nested" / "b.bin").write_bytes(b"x" * 5)
    assert directory_size_bytes(tmp_path) == 15


def test_directory_size_of_missing_directory_is_zero(tmp_path):
    assert directory_size_bytes(tmp_path / "missing") == 0


def test_format_size_shows_gb_and_mb():
    assert format_size(1536 * 1024**2) == "1.50 GB (1,536.00 MB)"
    assert format_size(0) == "0.00 GB (0.00 MB)"
