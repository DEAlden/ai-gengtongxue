"""Offline checks of a source record and the rendered evidence. Uses no network service."""

from pathlib import Path
import tempfile, json, sys, subprocess, hashlib
from source_record import read_record


def main():
    with tempfile.TemporaryDirectory(prefix="audit-sources-") as tmp:
        root = Path(tmp)
        raw = root / "sources.json"
        ref = root / "baseline.txt"
        ref.write_text("Synthetic reference input.", encoding="utf-8")
        main = root / "paper.txt"
        main.write_text(
            "Compared with ModelA, our method reduces MAE by 0.23.", encoding="utf-8"
        )
        table = root / "scores.csv"
        table.write_text(
            "method,MAE,RMSE\nModelA,0.90,1.20\nProposed,0.72,0.99\n", encoding="utf-8"
        )
        row = dict(
            title="Synthetic <test>",
            note="Synthetic case & notes",
            status="checked",
            version="Example 1",
            location="Table 5",
            accessed="2026-04-10",
            url="https://example.org/paper#table5",
            file=ref.name,
        )
        lead = dict(
            title="Catalog",
            status="lead",
            accessed=row["accessed"],
            url="https://example.org/test?id=abc",
            note="Only metadata",
        )
        missing = dict(
            title="Reference code",
            status="missing",
            accessed=row["accessed"],
            note="Unavailable",
        )

        def write(items):
            raw.write_text(json.dumps(items), encoding="utf-8")

        def call(out):
            return subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(Path(__file__).with_name("audit.py").resolve()),
                    main.name,
                    table.name,
                    "--reference",
                    ref.name,
                    "--sources",
                    raw.name,
                    "--out",
                    out,
                ],
                cwd=root,
                capture_output=True,
                text=True,
            )

        write([row, lead, missing, row])
        task = call("report")
        assert task.returncode == 0, task.stderr
        results = json.loads((root / "report/audit.json").read_text(encoding="utf-8"))
        r = results["public_sources"]
        assert r["counts"] == dict(checked=1, lead=1, missing=1)
        assert r["entries"][0]["sha256"] == hashlib.sha256(ref.read_bytes()).hexdigest()
        assert any(
            f["code"] == "gain_claim" and abs(f["details"]["recomputed"] - 0.18) < 1e-8
            for f in results["findings"]
        )
        for ext in ["md", "html"]:
            s = (root / "report" / ("report." + ext)).read_text(encoding="utf-8")
            assert (
                row["url"] in s
                and "<test>" not in s
                and "未取得" in s
                and "线索待核" in s
                and "已查原文" in s
            )
        lookup = results["sources"]
        for field, invalid in [
            ("status", "unverified"),
            ("version", ""),
            ("location", ""),
            ("file", "not-input.txt"),
            ("url", "http://example.org/test"),
            ("url", "https://example.org/page?token=test"),
            ("url", "https://example.org/#access_token=demo"),
            ("url", "https://127.0.0.1/doc"),
            ("url", "javascript:void(0)"),
            ("url", "https://example.org/%0A"),
        ]:
            write([{**row, field: invalid}])
            try:
                read_record(raw, lookup)
            except ValueError:
                continue
            raise AssertionError("invalid record accepted for " + field)
        result = call("bad")
        out = json.loads((root / "bad/audit.json").read_text(encoding="utf-8"))
        assert (
            result.returncode == 2
            and "public_sources" in out["failed"]
            and not out["public_sources"]
        )
        assert any(r["code"] == "gain_claim" for r in out["findings"])
        print("Source record, safe rendering, failed lookups and absolute changes OK")


if __name__ == "__main__":
    main()
