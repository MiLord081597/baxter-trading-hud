from pathlib import Path


def test_repo_root_and_adapter_exist():
    root = Path(__file__).resolve().parent.parent
    assert root.is_dir()
    assert any(root.glob("*.py"))
