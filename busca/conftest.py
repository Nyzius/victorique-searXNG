import pytest


@pytest.fixture(autouse=True)
def isolated_study(tmp_path,monkeypatch):
    """Do not mix the test client's observations with local usage."""
    import study
    import server
    monkeypatch.setattr(study,'FILE',tmp_path/'study.sqlite3')
    monkeypatch.setattr(server.searx_local,'observer',None)
    monkeypatch.setattr(server.searx_local,'DISABLED',set())
