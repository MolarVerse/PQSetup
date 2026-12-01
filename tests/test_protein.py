import pytest
from fastapi.testclient import TestClient

from pqsetup.api import create_app
from pqsetup.protein import prepare_protein_import, protein_available


@pytest.mark.parametrize(("name", "padding"), [("wrong.cif", "1"), ("model.pdb", "3"), ("model.pdb", "nan")])
def test_protein_endpoint_rejects_invalid_form(name, padding):
    response = TestClient(create_app()).post(
        "/api/structure/protein", files={"file": (name, b"END\n")},
        data={"padding_nm": padding},
    )
    assert response.status_code == 400


def test_missing_protein_extra(monkeypatch):
    monkeypatch.setattr("pqsetup.api.protein_available", lambda: False)
    client = TestClient(create_app())
    assert not client.get("/api/bootstrap").json()["can_prepare_protein"]
    response = client.post("/api/structure/protein", files={"file": ("model.pdb", b"END\n")})
    assert response.status_code == 503


@pytest.mark.skipif(not protein_available(), reason="Requires the protein extra")
def test_protein_alternate_locations_require_explicit_resolution(tmp_path):
    source = tmp_path / "source.pdb"
    source.write_text("ATOM      1  CA AALA A   1\n")
    with pytest.raises(ValueError, match="alternate atom locations"):
        prepare_protein_import(source, tmp_path, 1)
    assert list(tmp_path.iterdir()) == [source]
