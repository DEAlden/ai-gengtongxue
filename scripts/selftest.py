"""Offline behavioral checks on synthetic inputs; never read user material."""

from pathlib import Path
import csv, json, sys, tempfile, subprocess
import numpy as np


def main():
    with tempfile.TemporaryDirectory(prefix="ai-gengtongxue-test-") as temp:
        root = Path(temp)

        def save(name, data):
            (root / name).write_text(data, encoding="utf-8")
            return name

        def make_curve(name, values):
            with (root / name).open("w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["step", "score"])
                w.writerows(enumerate(values))
            return name

        def run(folder, inputs):
            sub = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-E",
                    "-s",
                    str(Path(__file__).with_name("audit.py").resolve()),
                    *inputs,
                    "--out",
                    folder,
                ],
                cwd=root,
                check=False,
                capture_output=True,
                timeout=150,
                text=True,
            )
            if sub.returncode:
                raise RuntimeError(sub.stderr)
            return json.loads((root / folder / "audit.json").read_bytes())

        t = np.arange(90)
        z = np.random.default_rng(42).standard_normal(len(t))
        v = 0.2 * t + 4 + z * (1 - t / 200)
        text = "An independent validation set was used to select the final training checkpoint before the group labels were unmasked for the frozen data subset in the registered study of external evaluation."
        cases = [
            save(
                "table.csv",
                "method,A↑,B↑,C↑,D↑,avg\nAlpha,71.0,74.0,77.0,81.0,75.75\nBeta,73.0,76.0,79.0,83.0,80.25\n",
            ),
            save(
                "r.csv",
                "model,dataset,seed,score,reported_mean\nA,bench,1,73.0,79.0\nA,bench,2,79.0,79.0\n",
            ),
            save(
                "subjects.csv",
                "sample_id,patient_id,split,label,prediction,reported_accuracy\na,opaque333,train,1,1,1.0\nb,opaque333,test,1,0,1.0\n",
            ),
            save("t.csv", "test,stat,df,p\nt,3.0,24,0.85\n"),
            save("ints.csv", "n,mean,integer\n3,1.25,yes\n"),
            save("raw.csv", "id,x,y\n1,2,8\n2,12,18\n3,8,14\n4,3,9\n5,9,15\n6,14,20\n"),
            save(
                "m.py",
                'from sklearn.model_selection import train_test_split\nZ = sc.fit_transform(X)\ntr, te = train_test_split(Z)\nz = np.random.randn(50)\nplt.plot(z)\nraise Exception("MUST NEVER RUN")\n',
            ),
            save("one.md", text + " " + r"\cite{absent}" + " " + "doi:10.1000/example"),
            save("two.txt", text + " Another draft. t(24) = 2.88, p = .95"),
            make_curve("log1.csv", v),
            make_curve("log2.csv", 5 * v + 8),
            save("sha.csv", "file,sha256\nm.py," + "f" * 64 + "\n"),
            "--reference",
            save(
                "ref.csv", "method,A↑,B↑,C↑,D↑,avg\nAlpha,71.0,74.0,77.0,83.9,76.475\n"
            ),
        ]
        r = run("positive", cases)
        types = {f["code"] for f in r["findings"]}
        needed = {
            "rng_match",
            "curve_affine",
            "statistic",
            "text_overlap",
            "fit_before_split",
            "plot_origin",
            "run_summary",
            "split_overlap",
            "accuracy",
            "baseline_change",
            "row_shift",
            "average",
            "digest_change",
            "raw_affine",
            "cite_missing",
        }
        assert needed <= types, (needed - types, r["warnings"])
        assert all(
            f["details"]["seed"] == 42
            for f in r["findings"]
            if f["code"] == "rng_match"
        )
        assert sum(f["code"] == "statistic" for f in r["findings"]) >= 3
        assert next(
            f["details"]["top_changes"]
            for f in r["findings"]
            if f["code"] == "baseline_change"
        ) == ["d"]
        assert (
            next(
                f["details"]["recomputed"]
                for f in r["findings"]
                if f["code"] == "average"
            )
            == 77.75
        )
        assert r["crossref"] == {} and r["counts"]["doi_unique"] == 1
        assert "opaque333" not in str(r) and "opaque333" not in (
            root / "positive/report.html"
        ).read_text(encoding="utf-8")
        p = run(
            "controls",
            [
                make_curve(
                    "unknown.csv", np.random.default_rng(857113).normal(size=90)
                ),
                save(
                    "clear.py",
                    "from sklearn.model_selection import train_test_split\ntr, te = train_test_split(X)\nX1 = sc.fit_transform(tr)\n",
                ),
                save(
                    "safe.csv",
                    "dataset,fold,split,patient_id\nA,1,train,q\nA,2,test,q\n",
                ),
                save("correct.csv", "method,X,Y,Z,avg\nA,1.3,2.7,2.5,2.2\n"),
                save("counts.csv", "n,mean,integer\n3,1.33,yes\n"),
                save("stats.csv", "test,stat,df,p\nt,0,5,1.00\n"),
            ],
        )
        assert not p["findings"], p["findings"]
        assert p["counts"]["averages_checked"] == 1 and p["counts"]["p_recomputed"] == 1
        assert p["counts"]["rng_series"] == 1
        try:
            run("positive", ["table.csv"])
        except RuntimeError as e:
            assert "输出目录已存在" in str(e)
        else:
            raise AssertionError("overwrote existing output")
        print(
            "通过合成样例检查，已验证",
            len(needed),
            "类提示，以及对照、隐私和防覆盖行为。",
        )
        print(" ".join(sorted(types)))


if __name__ == "__main__":
    main()
