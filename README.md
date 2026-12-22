<p align="center">
  <img src="assets/cover.png" width="100%" alt="ai-gengtongxue，论文与实验数据核查。图中是用 NumPy 种子 42 生成的合成曲线。">
</p>

<p align="center">
  <strong>给论文里的每个「提升了」，找一份算得出来的证据。</strong>
</p>

<p align="center">
  <a href="#why">ICLR 2027 事件</a>　/　<a href="#start">安装与试跑</a>　/　<a href="#demo">合成案例</a>　/　<a href="#checks">检查范围</a>　/　<a href="#evidence">复核方法</a>
</p>

**ai-gengtongxue** 是一个开源的论文核查 Skill。把论文、对照文献或实验记录交给它，可以定位需要复查的图表，重算关键数字，并把原文、计算结果和证据缺口放进同一份报告。可在 Codex 中使用，也可直接运行 Python 脚本。

> **默认开启 Agent 自主检索。** 核查公开论文，只需给标题、链接或公开 PDF。Agent 会主动查原文、关键基线和官方代码，展示来源链接与证据位置，并把“已查原文、线索待核、未取得”分开列在报告里。你不用先列参考文献，也不用逐条确认。
>
> 想只看手头材料，直接说“只查附件，不联网”。[查看检索流程和报告字段](references/search.md)

<a id="why"></a>
## 从 ETH Zürich 核查 ICLR 2027 投稿说起

一张图画了 6 种方法，每种方法 3 条细线、1 条粗线。假如几行 NumPy 代码就能重建这 24 条曲线，图中那些独特的转折还能解释为模型学到了什么吗？

2026 年 12 月 18 日，ETH Zürich 的 SRI Lab 发布了 [Numerical Irregularities in ICLR 2027 Submissions](https://www.sri.inf.ethz.ch/blog/iclr2027-irregularities)。团队让编程智能体编写可复算的检查程序，扫描 **42,705 篇投稿**，再由 AI 初筛、研究者人工复核。按团队当时的报告，65 篇存在重要数值异常，其中 35 篇涉及将随机生成的数字画成实验结果，65 篇中有 12 篇已被接收。

开头的例子来自 [Agent-Reflex 图 4(b)](https://www.sri.inf.ethz.ch/blog/iclr2027-irregularities#case-pIJ0FMoWhq)。SRI Lab 给出了能解释 2,424 个绘图点的[生成公式](https://www.sri.inf.ethz.ch/assets/blog/iclr2027-irregularities/pIJ0FMoWhq/t2_code_orpo.webp)。据该页面后续更新，作者说明这是一张误留的占位图，并撤回了基于这张图的比较结论。

**我们借鉴 ETH Zürich SRI Lab 公开的[核查思路](https://www.sri.inf.ethz.ch/blog/iclr2027-irregularities#faq)，独立开发了 ai-gengtongxue。** 它把其中几类问题变成可以在本地重复执行的检查。

| 值得追问的问题 | 可以怎样验证 |
| --- | --- |
| 那几条训练曲线为什么连抖动都相似？ | 读取 PDF 折线坐标，检查同色运行之间的差值，用曲线前段拟合候选模板，再比较后段与另一随机种子的误差。 |
| 为什么换了任务，整行成绩都恰好高 2 分？ | 对齐列名，查固定差值、部分单元格重合，以及均值和标准差同时相同的情况。 |
| 把基线换回原论文的数字，第一名还是它吗？ | 核对版本、数据划分和指标方向，再替换有差异的值，检查哪些列的排名改变。 |

> **先查图注。** 两张图用了同一张测试图？先看作者说的是「同一输入，不同方法」，还是「两次独立采集」。这句话决定了该不该继续追查。

<a id="start"></a>
## 安装与试跑

在 **Codex** 或 **Antigravity** 里，把这句话发给 Agent 就行。

```text
请把 https://github.com/DEAlden/ai-gengtongxue 安装为当前工具的全局 Skill，装好依赖并跑通自带示例。
```

装好后，新开一个会话，附上论文，试试这句。

```text
用 ai-gengtongxue 核查这篇公开论文。
```

<details>
<summary>手动安装到 Codex（macOS / Linux）</summary>

需要 Python 3.12 或 3.13。以下命令用 [uv](https://docs.astral.sh/uv/) 在技能目录内创建独立环境。已有同名目录时，先检查本地修改。

```bash
SKILL_DIR="$(printenv CODEX_HOME || echo "$HOME/.codex")/skills/ai-gengtongxue"
git clone --depth 1 https://github.com/DEAlden/ai-gengtongxue.git "$SKILL_DIR"
cd "$SKILL_DIR"
uv venv --python 3.13 .audit-env
uv pip install --python .audit-env/bin/python -r scripts/requirements.txt
bash scripts/run.sh examples/scores.csv examples/rewards.csv --out work/demo
```

打开 `work/demo/report.html` 查看结果。每次运行都使用新输出目录，避免覆盖已有证据。只用命令行时，可把仓库克隆到任意工作目录。[其他环境与文件格式](references/inputs.md)

</details>

<details>
<summary>手动安装到 Codex（Windows PowerShell）</summary>

需要 Python 3.12 或 3.13 和 [uv](https://docs.astral.sh/uv/)。

```powershell
$CodexHome = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME ".codex" }
$SkillDir = Join-Path $CodexHome "skills/ai-gengtongxue"
git clone --depth 1 https://github.com/DEAlden/ai-gengtongxue.git $SkillDir
Set-Location $SkillDir
uv venv --python 3.13 .audit-env
uv pip install --python .audit-env/Scripts/python.exe -r scripts/requirements.txt
.audit-env/Scripts/python.exe scripts/audit.py examples/scores.csv examples/rewards.csv --out work/demo
```

</details>

<a id="demo"></a>
## 论文说平均领先 0.2，计算器有不同意见

以下都是仓库自带的**合成数据**。假设三个测试集等权，分数越高越好。

| 方法 | Set-A | Set-B | Set-C | 表中平均分 | 重新计算 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Baseline | 80.4 | 83.1 | 83.7 | 82.4 | **82.4** |
| Proposed | 82.2 | 81.6 | 82.8 | **82.6** | 82.2 |

重算之后，第一名换了。下一步应先问清楚有没有加权，或者表头漏了一个测试集。把输入换成[修正后的表格](examples/corrected.csv)，可以验证这条提示是否消失。

再看封面上的曲线。它来自 [101 个模拟点](examples/rewards.csv)。程序跳过起点，用前 67 个点拟合，在后 33 个点上比较，找到了生成示例时使用的 `default_rng(42)`。

<p align="center">
  <img src="assets/report.png" width="96%" alt="实际运行示例报告。第一条记录说明均值差异，第二条显示模拟点与重建曲线的叠加图。">
</p>

[查看原表](examples/scores.csv)　/　[查看修正表](examples/corrected.csv)　/　[查看曲线数据](examples/rewards.csv)

<a id="checks"></a>
## 手里有什么，就从哪里查起

| 手头材料 | 重点检查 | 示例命令 |
| --- | --- | --- |
| 论文 PDF | 数字表、矢量曲线、内嵌图片 | `bash scripts/run.sh paper.pdf --out work/paper` |
| 可疑图页 | 散点、曲线差分、多次运行的偏差 | `bash scripts/run.sh paper.pdf --pages 6,9 --deep-plots --out work/plots` |
| 两篇相关论文 | 方法行、均值与标准差、文本和图像重合 | `bash scripts/run.sh paper.pdf --reference baseline.pdf --out work/compare` |
| 论文和源码 | 配置、模块调用、数据划分和评测口径 | `bash scripts/run.sh paper.pdf --project ./model --entry train.py --out work/code` |
| 样本和运行记录 | 跨集合重合、逐例预测、随机种子汇总 | `bash scripts/run.sh samples.csv runs.csv --out work/runs` |

统计检查还覆盖整数评分、独立样本 t 检验、部分置信区间和显著性标记。更多输入约定见[扩展检查](references/extended.md)。扫描件、图片里的表格、复杂公式和任意截取的曲线都可能漏检。源码检查只做静态分析，工具不会执行待查项目。

<a id="evidence"></a>
## 怎样读一份报告

先打开 **`report.html`**。Agent 核查公开论文时会附上公开资料检索记录，便于从链接回到相应版本和图表。`report.md` 方便引用，`audit.json` 保留输入摘要和运行参数。有对应证据时还会生成 `evidence.csv`、`curves.csv` 和逐点对照文件。

- **可复算差异**　写明使用的分母、权重、舍入方式和复算结果。
- **待核线索**　先排除图例、共用对照、重复导出、单位换算等正常解释。
- **未核验**　列出缺少的材料。只有 PDF 时，无法从图中确认训练是否按文中方式执行。

<details>
<summary><strong>这个 Skill 在公开案例上试过吗？</strong></summary>

开发时用 [Agent-Reflex 第一版](https://arxiv.org/abs/2610.17953v1) 第 9 页图 4(b) 做过复算。默认参数可以重建 20 条曲线。根据 ETH 已披露的分段趋势加入 `--onset 20:25` 后，可以重建全部 24 条。对照的是 PDF 绘图坐标，未复跑训练。

此外，按 ETH 的分组检查了另 50 组、64 篇投稿的[公开存档版本](https://huggingface.co/datasets/ngocquanofficial/iclr2027-submissions)。34 组随机数案例中，最初的重建规则只在 1 组找到匹配。参考公开案例改进后，在已知目标页上，扩展检查对 27 组给出了局部匹配信号。另有 6 组依赖个案公式复算，15 组采用原表或图文对照，2 组因版本不同未能复核指定内容。

这批已知案例用于开发和回归测试。评估检出率与误报率还需要独立样本。详见[检测方法与限制](references/methods.md)。

</details>

> [!IMPORTANT]
> **保密材料请先核对使用权限。** 命令行默认离线，只有显式使用 `--online-doi` 才向 Crossref 发送 DOI。Agent 默认自主检索公开资料，其运行环境也可能使用云端服务。涉及未公开稿件、审稿内容或个人数据时，先核对所在机构和会刊的规则，避免外发原文与报告。

## 复查与贡献

欢迎提交可复现的漏报或误报。请使用最小合成样例，说明预期结果和实际输出，勿上传未公开论文、私人日志或身份信息。

```bash
.audit-env/bin/python scripts/selftest.py
.audit-env/bin/python scripts/test_upgrade.py
.audit-env/bin/python scripts/test_plots.py
.audit-env/bin/python scripts/test_sources.py
```

[技能入口](SKILL.md)　/　[综合核查手册](references/integrity.md)　/　[论文与代码核查](references/evidence.md)　/　[致谢与引用](references/sources.md)

本项目采用 [MIT 许可证](LICENSE)。复用模块的原始许可证保留在 [scripts/vendor](scripts/vendor/)。
