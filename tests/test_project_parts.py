from mccad.packages import publish_files, save
from mccad.project_parts import ProjectPartsRequest, project_parts


def test_estimate_tracks_geometry_and_exact_wcp_prices(tmp_path, monkeypatch):
    monkeypatch.setenv("MCCAD_OUT", str(tmp_path))
    monkeypatch.setattr(
        "mccad.project_parts.live_prices",
        lambda keys: {
            key: {"unit_minor": 1234, "currency": "USD", "basis": "vendor_storefront"}
            for key in keys
        },
    )
    v2 = tmp_path / "v2"
    v2.mkdir()
    for count in (4, 8):
        draft = v2 / "draft"
        draft.mkdir()
        members = {f"body{i}": {"part": "tube"} for i in range(count)}
        save(draft, "plan.json", {"model": {"occurrences": members}})
        (draft / "buy.csv").write_text(
            "sku,item,quantity,order_url,reference_url,note\n"
            f"WCP-0922,Tube,{count},https://wcproducts.com/products/wcp-0922,"
            "https://wcproducts.com/products/wcp-0922,Test\n"
        )
        valid = publish_files(
            draft, {"project": "fixture", "solids": count, "swerve": {"vendor": None}}
        )
        report = project_parts(ProjectPartsRequest(handle=valid["handle"]))
        assert report["items"][0]["occurrences"] == list(members)
        assert report["subtotal_minor"] == {"USD": 1234 * count}
        offline = project_parts(ProjectPartsRequest(handle=valid["handle"], refresh=False))
        assert offline["subtotal_minor"] == {}
        assert offline["unpriced_purchase_lines"] == 1
