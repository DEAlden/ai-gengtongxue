# 输入与复查

## 使用方法

从技能目录调用 `bash scripts/run.sh --help`。启动器先用 `AI_GENGTONGXUE_PYTHON` 指定的解释器，再查找技能目录内的 `.audit-env` 和 Codex 配套的独立环境，最后用 `python3`。使用 Python 3.12 或 3.13。新机器缺包时，在可写工作区按需建立独立环境，不修改系统 Python。

```bash
uv venv --python 3.13 .audit-env
uv pip install --python .audit-env/bin/python -r scripts/requirements.txt
.audit-env/bin/python -B scripts/audit.py paper.pdf --out audit-new
```

没有 uv 时可用 `python3 -m venv .audit-env` 和该环境的 `python -m pip install -r scripts/requirements.txt`。在 Windows 使用虚拟环境中的 `Scripts/python.exe` 调用 `scripts/audit.py`。

运行 `python scripts/selftest.py`、`python scripts/test_upgrade.py`、`python scripts/test_plots.py` 和 `python scripts/test_sources.py` 可执行本地合成测试，不读取论文或个人材料。该命令中的 python 须为安装了上述依赖的解释器。

## 公开资料检索

公开论文默认由 Agent 查找对照资料并填写 [检索记录](search.md)。脚本的 `--sources` 参数读取本地 JSON，展示来源和复核状态，不会打开清单里的网址或其他文件。直接使用命令行时仍可离线检查。

## 文件与角色

直接传入多个常规文件，不递归遍历目录，不跟踪符号链接，不执行脚本。`--reference FILE` 可重复，供跨文件比对，跳过对照文件本身的随机数搜索。部分单文件规则也会作用在对照材料中，注意区分归属。`--pages 3,8-10` 限制所有 PDF 的物理页码。文件名相同会自动加序号。

| 材料 | 实际读取内容 |
|---|---|
| PDF | 页面文字、矢量线段、可解码的内嵌位图、部分数字表。扫描 PDF 缺少文字时需人工复查。 |
| DOCX、TXT、MD、TEX、BIB | 文字和 DOI，Word 主文档表格与部分内嵌图，常规 Markdown 表、LaTeX tabular、引用键及文献条目键。复杂宏、多层表头、脚注和修订痕迹需回看源文件。 |
| CSV、TSV、XLSX、JSON、JSONL | UTF-8 记录，第一行是列名。Excel 仅读缓存值，检查每张表。JSON 使用对象数组、单个对象或含 records 的对象。不要把敏感原始数据包括在公开报告中。 |
| PNG、JPEG、BMP、TIFF、WebP | 方向校正后比较 RGB 像素，在灰度图上检查几何匹配。多帧只取首帧。MP4、MOV、MKV、AVI、WebM 仅比较文件摘要。 |
| PY、IPYNB、LOG | 静态检查 Python 调用，Notebook 分单元读取。自由格式日志只做文本筛查，运行统计需转为结构化记录。 |

## 结构化文件

每张表用一种格式。字段名忽略大小写、空格和下划线。缺字段时不得猜测材料含义。下表给出可使用的表头。

| 类型 | 字段举例和约定 |
|---|---|
| 结果表 | `method,taskA↑,taskB↑,taskC↑,taskD↑,avg`。仅在末列为明确均值且各分项齐全时重算。不同文件的同名列按名称配对。 |
| 曲线 | `step,model_A,model_B`。首列也可用 epoch、iter、x、time。用 `--curve data.csv` 指定其他首列。每条曲线无缺失、横轴严格单调。比较噪声时按行序号等间隔建模。 |
| 原始测量 | `sample_id,measure_A,measure_B,measure_C`。无标准列名可用 `--raw data.csv`，首列作标识。 |
| 划分和预测 | `dataset,fold,split,sample_id,patient_id,content_hash,label,prediction,model,reported_accuracy`。至少给 split 和一个 ID 或哈希。同一数据集、同一折内合并材料。多任务应分别执行，避免混合标签。逐行比较标签字符串，准确率可用 0 到 1 或百分数。 |
| 运行记录 | `model,dataset,split,metric,config,fold,seed,score,reported_mean,reported_sd,reported_n`。seed 和 score 必填。每次独立运行一行。标准差使用样本分母。 |
| 统计检验 | `test,stat,df,df2,p,alternative`。t 或 z 默认为双侧，可指定 less、greater。F 和 chi2 按右尾计算。提供精确小数，不能用阈值代替原值。正文中如 t(24) = 2.88, p = .95 的明确表述也会触发重算。 |
| 样本统计 | `n,mean,sd,integer,items,count,percent,estimate,ci_low,ci_high`。按需提供。integer 设为 yes 只适用于整数评分，items 默认 1。percent 为 0 到 100。 |
| 指标 | `tp,fp,fn,precision,recall,f1`。提供混淆矩阵计数，或同时提供精确率、召回率及 F1。 |
| 文件清单 | `file,sha256`，配合命令行中提供的同名文件。只匹配唯一的文件名，不会自动打开清单所指路径。 |

如果主材料缺少相关列，先查是否能在授权范围内从原始导出中提取，保留列映射、原行号和舍入方式。不要自行填补数据。未授权上传时保持默认离线。`--online-doi` 只将提取的 DOI 发往 Crossref，默认最多 40 条，可用 `--doi-limit` 调整。Crossref 查不到的 DOI 还可能来自其他注册机构。

## 结果文件

- `report.html` 包含筛选、逐条参数和嵌入式图证。`report.md` 便于复核。`audit.json` 记录输入摘要、软件版本、检查参数、失败项和结构化证据。
- `curves.csv` 仅在读取到曲线时生成，包含原始坐标。`pdf_tables.json` 仅在识别到 PDF 表格时生成，保存表格候选。`Fxxx.csv` 是匹配的逐点数据，`Fxxx-1.png` 等为图像匹配框。文件中的原文片段、图表、坐标和路径名可能含敏感信息，未经许可不外发。
- 返回码 2 表示参数有误或存在未完成的处理，优先检查错误文本和报告。返回码 0 也要查看 warnings 和覆盖范围。数值本身不表示是否存在不端。
