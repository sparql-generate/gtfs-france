"""The inhabitants of the feeds (scripts/population.py), on a small ODS file written here: the
base of the transport authorities itself is not downloaded by the tests."""
import os
import sys
import zipfile

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import population as P  # noqa: E402

CONTENT = """<?xml version="1.0" encoding="UTF-8"?>
<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">
<office:body><office:spreadsheet>
<table:table table:name="Notice"><table:table-row><table:table-cell><text:p>Read me</text:p></table:table-cell></table:table-row></table:table>
<table:table table:name="AOM">
<table:table-row><table:table-cell table:number-columns-repeated="3"/></table:table-row>
<table:table-row>
 <table:table-cell><text:p>N° SIREN</text:p></table:table-cell><table:table-cell><text:p>Nom de l'AOM</text:p></table:table-cell>
 <table:table-cell><text:p>Population municipale</text:p></table:table-cell><table:table-cell><text:p>Population totale</text:p></table:table-cell>
</table:table-row>
<table:table-row>
 <table:table-cell><text:p>242000354</text:p></table:table-cell><table:table-cell><text:p>CA de Bastia</text:p></table:table-cell>
 <table:table-cell office:value-type="float" office:value="61234"><text:p>61 234</text:p></table:table-cell><table:table-cell><text:p>62000</text:p></table:table-cell>
</table:table-row>
<table:table-row>
 <table:table-cell><text:p>200041317</text:p></table:table-cell><table:table-cell><text:p>CA du Niortais</text:p></table:table-cell>
 <table:table-cell><text:p>120000</text:p></table:table-cell><table:table-cell><text:p>121000</text:p></table:table-cell>
</table:table-row>
</table:table>
</office:spreadsheet></office:body></office:document-content>
"""


def test_authorities_and_feeds(tmp_path):
    ods = tmp_path / "base.ods"
    with zipfile.ZipFile(ods, "w") as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument.spreadsheet")
        z.writestr("content.xml", CONTENT)
    auth = P.authorities(P.ods_sheets(str(ods)))
    assert auth == {"242000354": ("CA de Bastia", 61234), "200041317": ("CA du Niortais", 120000)}
    manifest = [dict(feed="r83962", dataset_id="d1"), dict(feed="r82352", dataset_id="d2"), dict(feed="sncf", dataset_id="d3"),
                dict(feed="x", dataset_id="d4")]
    owned = {"d1": ["242000354"], "d2": ["200041317"], "d3": [], "d4": ["242000354", "999999999"]}
    rows = P.feeds_population(manifest, owned, auth)
    assert [(f, p) for f, _, _, p in rows] == [("r83962", 61234), ("r82352", 120000)]


def test_owners_from_the_catalogue():
    owned = P.owners()
    if owned:                                   # the records of the snapshot are in the repository
        assert any(owned.values())
