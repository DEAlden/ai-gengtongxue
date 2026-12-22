"""Local paired integration tests for the first public release. All inputs are synthetic."""

from pathlib import Path
import json, subprocess, sys, tempfile
import numpy as np
from PIL import Image


def fixture(root, bad):
    root.mkdir()

    def put(n, text):
        p = root / n
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    gain = 6 if bad else 2
    put(
        "paper.md",
        f"""# Validation

We train SampleNet for 40 epochs with a batch size of 32. We report macro-F1.
SampleNet improves accuracy over BaseNet by {gain}.0 percentage points.

| Method | Accuracy ↑ | Latency ↓ |
|---|---|---|
| BaseNet | 81.0 | 14.0 |
| SampleNet (ours) | 83.0 | 13.2 |

For an independent endpoint we report r(24) = .86, p {"> .30" if bad else "< .001"}.
OR = 2.00, 95% CI [1.40, 2.86], p {"= 0.72" if bad else "< 0.001"}.
共120例，其中男58例、女{60 if bad else 62}例。
""",
    )
    put(
        "code/train.py",
        f"""from network import SampleNet
model=SampleNet()
batch_size={16 if bad else 32}
epochs=40
s=f1_score(y_true,y_pred,average="{"micro" if bad else "macro"}")
raise SystemExit('do not execute this repository')
""",
    )
    put(
        "code/network.py",
        "class SampleNet:\n    def forward(self, x):\n        return "
        + ("x" if bad else "self.net(x)")
        + "\n",
    )
    put("code/data/ignored.py", "learning_rate=0.37\n")
    put("code/.env", "secret=ignore.example.test\n")
    put(
        "score.csv",
        "n,mean,sd,integer,min,max\n5,3.00,"
        + ("0.25" if bad else "1.00")
        + ",yes,1,5\n",
    )
    put(
        "trial.csv",
        "design,m1,sd1,n1,m2,sd2,n2,p\nindependent,5.10,1.20,20,4.00,1.10,20,"
        + ("0.7" if bad else "<0.01")
        + "\n",
    )
    put(
        "total.csv",
        "Arm,N\nOriginal,35\nReplication,17\nTotal," + ("57" if bad else "52") + "\n",
    )
    put(
        "an.csv",
        "Source,SS,df,MS,F,p\nBetween,12.00,2,"
        + ("17.00" if bad else "6.00")
        + ",3.00,0.075\nWithin,36.00,18,2.00,,\nTotal,48.00,20,,,\n",
    )
    put(
        "biblio.bib",
        "@article{one, title={Learning in Images and Videos}, year={2025}, doi={10.1234/test001}}\n@article{two, title={A trial of independent genetic variables}, year={2024}, doi={10.1234/"
        + ("test001" if bad else "test002")
        + "}}\n",
    )
    x = [12.3, 26.1, 16.8, 32.5, 46.5, 92.5, 77.3, 34.1]
    for name, col in [("a", x), ("b", [15.6, 22.1] + (x if bad else x[::-1]))]:
        put(
            name + ".csv",
            "sample_id,result\n" + "".join(f"{i},{v}\n" for i, v in enumerate(col)),
        )
    # Synthetic, one-panel chart. Starting at 10 is intentional.
    a = np.full((250, 360), 255, np.uint8)
    for i, height in enumerate([50, 100, 150, 110 if bad else 200]):
        a[220 - height : 220, 35 + 80 * i : 75 + 80 * i] = 30
    Image.fromarray(a).save(root / "chart.png")
    put(
        "bars.csv",
        "image,baseline,reported\nchart.png,10,20\nchart.png,10,30\nchart.png,10,40\nchart.png,10,50\n",
    )
    return root


def test(root):
    root = Path(root)
    run = Path(__file__).resolve().with_name("audit.py")
    for bad in (True, False):
        inputs = fixture(root / ("inconsistent" if bad else "corrected"), bad)
        folder = inputs.parent / (inputs.name + "-report")
        files = sorted(str(p.name) for p in inputs.iterdir() if p.is_file())
        res = subprocess.run(
            [
                sys.executable,
                "-B",
                "-E",
                "-s",
                str(run),
                *files,
                "--project",
                "code",
                "--entry",
                "train.py",
                "--out",
                str(folder.resolve()),
            ],
            cwd=inputs,
            capture_output=True,
            text=True,
            timeout=160,
        )
        if res.returncode:
            raise AssertionError(res.stderr)
        raw = (folder / "audit.json").read_text(encoding="utf-8")
        report = json.loads(raw)
        findings = report["findings"]
        flags = {q["code"] for q in findings}
        print(inputs.name, report["counts"], flags)
        assert not report["failed"]
        assert (
            "ignore.example.test" not in raw and "ignored.py" not in report["sources"]
        )
        assert report["import_graph"] == ["network.py", "train.py"]
        assert (
            report["counts"]["bars_compared"] == 4
            and report["counts"]["two_group_tests"] == 1
        )
        assert (
            report["counts"]["improvements_checked"] == 1
            and report["counts"]["settings_compared"] == 3
        )
        assert (folder / "evidence.csv").exists()
        if bad:
            needed = {
                "gain_claim",
                "setting_conflict",
                "placeholder_module",
                "two_group_t",
                "integer_sd",
                "ci_p_inconsistent",
                "subgroup_sum_mismatch",
                "statistic",
                "bar_mismatch",
                "table_total_mismatch",
                "copied_block",
                "doi_title_conflict",
                "anova_table_inconsistent",
            }
            assert needed <= flags, needed - flags
            assert {
                f["details"]["field"]
                for f in findings
                if f["code"] == "setting_conflict"
            } == {"f1_score", "batch"}
        else:
            assert not flags, [(f["code"], f["observation"]) for f in findings]
    print("Paired tests OK")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ai-gengtongxue-test2-") as home:
        test(home)
