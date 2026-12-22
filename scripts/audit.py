#!/usr/bin/env python3
"""Offline research integrity screening. Run with --help. Outputs are evidence for review."""

import os, sys

sys.dont_write_bytecode = True
for key in (
    "VECLIB_MAXIMUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "OMP_NUM_THREADS",
    "MKL_NUM_THREADS",
):
    os.environ[key] = "1"
import source_record
import argparse, hashlib, platform, datetime
from collections import Counter, defaultdict
from pathlib import Path
from importlib.metadata import version
import ingest, tables, curves, language, media, render, verify, evidence, plots


def digest(f):
    h = hashlib.sha256()
    with f.open("rb") as hdl:
        for b in iter(lambda: hdl.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def parse(argv):
    p = argparse.ArgumentParser(
        description="离线检查论文和数据，必须指定新输出目录。默认不联网。"
    )
    p.add_argument("files", nargs="*", metavar="FILE")
    for k, v in [
        ("reference", "对照材料"),
        ("curve", "首列为横轴的曲线 CSV"),
        ("raw", "首列为样本号的原始测量 CSV"),
    ]:
        p.add_argument(
            "--" + k, action="append", default=[], metavar="FILE", help=v + "，可重复"
        )
    p.add_argument(
        "--project", type=Path, help="只读检查指定源码根目录中的 Python 和配置文件"
    )
    p.add_argument(
        "--entry",
        action="append",
        default=[],
        help="相对于源码根目录的入口文件，可重复",
    )
    p.add_argument("--sources",type=Path,metavar="JSON",help="并入 Agent 的公开资料检索记录，不访问文件内的链接")
    p.add_argument("--out", required=True, type=Path, help="新目录，拒绝覆盖")
    p.add_argument("--pages", help="所有 PDF 的物理页号，例如 1,3-5")
    p.add_argument("--skip-rng", action="store_true", help="跳过随机序列比对")
    p.add_argument("--skip-local-images", action="store_true", help="跳过局部图像匹配")
    p.add_argument(
        "--seeds",
        default="0,1,7,42,123,1234,2023,2024,2025,2026,2027",
        help="已知模拟种子列表",
    )
    p.add_argument("--blocks", type=int, default=32, help="比较前几个等长模拟片段")
    p.add_argument("--offsets", default="0,1,2,3,4,5,10", help="额外跳过的模拟输出数")
    p.add_argument("--trim", type=int, default=1, help="跳过曲线起始锚点数，默认 1")
    p.add_argument("--max-points", type=int, default=2048)
    p.add_argument("--exp-scale", default="10,32", help="指数趋势的时间常数，逗号分隔")
    p.add_argument(
        "--onset",
        action="append",
        default=[],
        metavar="START:SCALE",
        help="已知分段趋势的起点及时间常数，示例 20:25",
    )
    p.add_argument(
        "--online-doi",
        action="store_true",
        help="仅获明确授权后向 Crossref 发送所提取的 DOI",
    )
    p.add_argument("--doi-limit", type=int, default=40)
    p.add_argument(
        "--deep-plots",
        action="store_true",
        help="额外扫描散点、成组偏差和增量，成本较高",
    )
    p.add_argument(
        "--plot-seeds",
        default="0,1,2,3,4,5,7,11,12,13,21,22,23,24,31,42,43,100,123,200,908,1234,2023,2024,2025,2026,2027",
    )
    args = p.parse_intermixed_args(argv)
    try:
        args.plot_seeds = list(
            dict.fromkeys(int(x) for x in args.plot_seeds.split(","))
        )
        if (
            len(args.plot_seeds) < 2
            or len(args.plot_seeds) > 48
            or min(args.plot_seeds) < 0
            or max(args.plot_seeds) >= 2**32
        ):
            raise ValueError()
    except ValueError:
        p.error("--plot-seeds 需要 2 至 48 个不同的非负 32 位整数。")
    if args.skip_rng and args.deep_plots:
        p.error("--skip-rng 与 --deep-plots 不可并用。")
    try:
        if args.pages:
            pages = set()
            for token in args.pages.split(","):
                s = token.split("-")
                i = int(s[0])
                j = int(s[-1])
                if len(s) > 2 or not 1 <= i <= j <= 50000:
                    raise ValueError("无效页码")
                pages.update(range(i, j + 1))
            args.pages = sorted(pages)
        for name, cap, maxval in [("seeds", 64, 2**32 - 1), ("offsets", 32, 4096)]:
            z = list(dict.fromkeys(int(x) for x in getattr(args, name).split(",")))
            if not 1 <= len(z) <= cap or min(z) < 0 or max(z) > maxval:
                raise ValueError("无效 " + name)
            setattr(args, name, z)
        args.exp_scale = sorted(set(float(x) for x in args.exp_scale.split(",")))
        args.onset = [tuple(map(float, x.split(":"))) for x in args.onset]
        if (
            len(args.onset) > 3
            or len(args.exp_scale) > 5
            or not all(0.01 < x < 100000 for x in args.exp_scale)
            or not all(
                len(x) == 2 and 0 <= x[0] < 10000 and 0.01 < x[1] < 100000
                for x in args.onset
            )
        ):
            raise ValueError("无效趋势参数")
        if not (
            1 <= args.blocks <= 128
            and 0 <= args.trim <= 128
            and 32 <= args.max_points <= 10000
            and 1 <= args.doi_limit <= 500
        ):
            raise ValueError("数值选项超出支持范围")
    except ValueError as e:
        p.error(str(e))
    if args.out.exists() or args.out.is_symlink():
        p.error("输出目录已存在，请换用一个新目录。")
    inputs = []
    seen = set()
    for role, paths in [
        ("main", args.files),
        ("curve", args.curve),
        ("raw", args.raw),
        ("reference", args.reference),
    ]:
        for raw in paths:
            f = Path(raw).expanduser()
            if not f.is_file() or f.is_symlink():
                p.error(f"请给出常规文件，不能是目录或符号链接，{f}")
            if f.resolve() in seen:
                p.error(f"同一文件不可重复输入，{f}")
            if role in ("raw", "curve") and f.suffix.lower() not in (".csv", ".tsv"):
                p.error("专用曲线和原始测量入口读取 CSV 或 TSV")
            seen.add(f.resolve())
            inputs.append((role, f))
    if args.entry and not args.project:
        p.error("指定 --entry 需要配合 --project。")
    if args.project:
        try:
            extra = evidence.project_inputs(args)
        except (OSError, ValueError) as e:
            p.error(str(e))
        for f in extra:
            if f.resolve() not in seen:
                inputs.append(("project", f))
        if len(inputs) > 600:
            p.error("单次最多处理 600 个文件，请缩小源码范围。")
    if not any(role != "reference" for role, f in inputs):
        p.error("至少提供一份待检查材料。")
    return args, inputs


class Audit:
    def __init__(self, args):
        self.args = args
        self.out = args.out
        self.sources = {}
        self.public_sources = {}
        self.findings = []
        self.warnings = []
        self.counts = Counter()
        self.curves = []
        self.clouds = []
        self.deep_hits = []
        self.table_inventory = []
        self.rows = []
        self.images = []
        self.texts = defaultdict(list)
        self.cites = defaultdict(set)
        self.bibs = defaultdict(list)
        self.dois = defaultdict(list)
        self.resolved = {}
        self.manifests = []
        self.pdf_tables = []
        self.predictions = defaultdict(list)
        self.members = defaultdict(list)
        self.failed = []
        self.seen_extra = set()
        self.in_bibliography = set()
        self.passages = defaultdict(list)
        self.bars = defaultdict(list)
        self.blocks = []
        self.paper_tables = []
        self.code_files = {}
        self.trace = []
        self.reviewer_notes = []
        if args.project:
            self.warn(
                "源码检查限于指定目录的 Python 和常见配置文件。静态调用关系仍需核对运行入口、注册机制与实际日志。"
            )

    def is_ref(self, src):
        return self.sources[src]["role"] == "reference"

    def warn(self, msg):
        msg = str(msg)
        if msg not in self.warnings:
            self.warnings.append(msg)

    def flag(
        self,
        code,
        title,
        loc,
        why,
        check,
        details=None,
        *,
        fact=False,
        lines=None,
        extra=None,
        panels=None,
    ):
        self.counts[code] += 1
        if len(self.findings) >= 1600 or self.counts[code] > 200:
            self.warn("触发输出上限，单类最多显示 200 条，共最多 1600 条。请分批复核。")
            return
        f = dict(
            id=f"F{len(self.findings) + 1:03d}",
            code=code,
            title=title,
            where=loc,
            observation=why,
            followup=check,
            level="可复算差异" if fact else "待核线索",
            details=details or {},
        )
        if lines is not None:
            f["plot"] = [[float(x) for x in v] for v in lines]
        if extra is not None:
            f["coordinates"] = render.coordinates(self.out, f["id"], extra)
        if panels is not None:
            f["panels"] = render.panels(self.out, f["id"], panels)
        self.findings.append(f)

    def load(self, role, path):
        name = (
            path.relative_to(self.args.project).as_posix()
            if role == "project"
            else path.name
        )
        if name in self.sources:
            i = 2
            while f"{i}_{path.name}" in self.sources:
                i += 1
            name = f"{i}_{path.name}"
        size = path.stat().st_size
        sig = digest(path)
        self.sources[name] = dict(
            role=role, name=path.name, sha256=sig, bytes=size, status="已读取"
        )
        for k, v in self.sources.items():
            if k != name and sig == v["sha256"] and role != "project":
                self.flag(
                    "file_copy",
                    "输入文件逐字节相同",
                    [k, name],
                    f"文件摘要相同，SHA-256 为 {sig}。",
                    "核实是否重复提供同一文件。",
                    fact=True,
                )
                self.sources[name]["status"] = "完全相同，未重复解析"
                return
        try:
            if size > 150_000_000 and path.suffix.lower() not in (
                ".mp4",
                ".avi",
                ".mov",
                ".mkv",
                ".webm",
            ):
                raise ValueError("超过单文件 150 MB 限制")
            ingest.read(self, name, path, role)
        except Exception as e:
            self.sources[name]["status"] = "未完整读取"
            self.failed.append(name)
            self.warn(f"{name} 读取不完整，{type(e).__name__}，{str(e)[:180]}")

    def check(self):
        for r, w in self.manifests:
            name = Path(r.get("file") or r.get("artifact", "")).name
            keys = [k for k, v in self.sources.items() if v["name"] == name]
            if len(keys) != 1:
                self.warn(w + " 指向的文件未提供或重名，未检查摘要。")
                continue
            k = keys[0]
            self.counts["manifest_checks"] += 1
            if self.sources[k]["sha256"] != r["sha256"].lower().strip():
                self.flag(
                    "digest_change",
                    "当前文件与清单的 SHA-256 不同",
                    [w, k],
                    "实测摘要见文件清单。",
                    "核实版本、导出方式和清单来源。",
                    fact=True,
                )
        steps = [
            tables.compare_rows,
            tables.compare_samples,
            language.similarity,
            language.bib,
            verify.bibliography,
            verify.cross_blocks,
            verify.partial_pm,
            verify.barcheck,
            evidence.check_claims,
            evidence.source_review,
            evidence.trace_entries,
            media.compare,
            curves.correlate,
            curves.mean_alignment,
        ]
        if not self.args.skip_rng:
            steps.extend([curves.rng_signals, plots.run])
        else:
            self.warn("本次未做随机数模板比对。")
        for fn in steps:
            try:
                fn(self)
            except Exception as err:
                self.failed.append(fn.__name__)
                self.warn(fn.__name__ + " 未完整执行，" + repr(err)[:200])
        if self.counts["images_unread"]:
            self.warn("部分内联位图没有可用的 PDF 对象编号。")

    def results(self):
        return dict(
            skill="ai-gengtongxue",
            version="1.0.0",
            created=datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
            runtime=dict(
                python=platform.python_version(),
                platform=platform.system(),
                **{
                    p: version(p)
                    for p in [
                        "numpy",
                        "scipy",
                        "PyMuPDF",
                        "opencv-python-headless",
                        "Pillow",
                        "openpyxl",
                    ]
                },
            ),
            options={
                k: v
                for k, v in vars(self.args).items()
                if k not in ("out", "files", "reference", "curve", "raw", "project", "sources")
            },
            sources=self.sources,
            public_sources=self.public_sources,
            evidence=self.trace,
            import_graph=getattr(self, "import_graph", []),
            counts=dict(self.counts),
            failed=self.failed,
            warnings=self.warnings,
            table_inventory=self.table_inventory,
            curve_count=len(self.curves),
            image_count=len(self.images),
            doi_locations=dict(self.dois),
            crossref=self.resolved,
            findings=self.findings,
        )


def main():
    opt, files = parse(sys.argv[1:])
    opt.out.mkdir(parents=True, exist_ok=False)
    a = Audit(opt)
    for role, f in files:
        a.load(role, f)
    source_record.capture(a)
    a.check()
    evidence.record(a)
    render.save(a)
    print(
        f"文件 {len(a.sources)} 份，曲线 {len(a.curves)} 条，表格 {a.counts['tables']} 个，待复核记录 {len(a.findings)} 条。"
    )
    for msg in a.warnings[:10]:
        print("注意，" + msg, file=sys.stderr)
    print(source_record.display(a))
    print(a.out / "report.html")
    return 2 if a.failed else 0


if __name__ == "__main__":
    sys.exit(main())
