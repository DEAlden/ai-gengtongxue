# 规则来源与许可

曲线核查参考 [ETH Zürich SRI Lab 的公开说明](https://www.sri.inf.ethz.ch/blog/iclr2027-irregularities#faq)。

前一组直接复用选定的源文件或函数，版权与许可随包保留。后一组仅参考审查方法。链接固定到本次核对的仓库版本。

## 本地复用的代码

- [HoneyMeta/geng-skills](https://github.com/HoneyMeta/geng-skills/tree/9842af8600847da9a550babfc53f135659ef17f8) 选用正文统计检验、比值置信区间、表格算术、回归与方差分析、显著性符号和离线题录核查。改用包内相对导入，保留极小 p 值精度，修正英文句号处的识别，并改写部分提示。许可见 [MIT](../scripts/vendor/geng-skills.LICENSE)。

- [Get-AI-Team/paper-lie-detector](https://github.com/Get-AI-Team/paper-lie-detector/tree/9cb917d76d126162ba75fb5ce7249ff05e5adebe) 选用整数均值和标准差、独立样本 t 检验及其数学函数。去除命令行入口。假设核查与跨表重复片段检查参考了候选解释和原始数据核对方法。许可见 [MIT](../scripts/vendor/paper-lie-detector.LICENSE)。

- [adu2077/papercheck](https://github.com/adu2077/papercheck/tree/02049fdbd31645b4d12ac74ab40d329ae04d53a6) 从 chart_consistency.py 选用柱形定位，改为只接收显式提供的图像数组。另写了允许非零线性基线的尺度核对。许可见 [MIT](../scripts/vendor/papercheck.LICENSE)。

## 独立实现时参考的审查方法

- [mikubaka88/CCFA-Skills](https://github.com/mikubaka88/CCFA-Skills/tree/d5b507e7c1521c5da477df094fc5e57a6c7a37bb) 借鉴 ccf-integrity-auditor 的结论、数值和引用语境分开复核。新增提升陈述与指定比较行、证据表的对应关系。

- [roclee2692/paper-forensics](https://github.com/roclee2692/paper-forensics/tree/2a15f575207c7c3611c70b626155257d747666ef) 借鉴机器学习领域的替代解释和数据溯源，按实验划分、版本、输入与计算预算复查。数值重合与曲线重建的实现独立编写。

- [PolarisFTL/paper-code-audit-skill](https://github.com/PolarisFTL/paper-code-audit-skill/tree/e95c2c4ba5af31b1aab9ffcc0fe66228d0e543d6) 先记录论文要求，沿实际入口寻找调用位置，分开记录静态差异与运行验证。项目读取、静态索引与声明对照由本技能实现。

- [Zhe9911/academic-fraud-detection-skill](https://github.com/Zhe9911/academic-fraud-detection-skill/tree/e5392f635a9f4bd35b482ea2a91751fe8357b05d) 采用按来源、观察、替代解释和补证材料分项记录的做法。复现报告单列缺失的输入与实际运行范围。

- [hassan-wajid/research-skills](https://github.com/hassan-wajid/research-skills/tree/453a338af07d8fa4a296c22475c438f6fedfaba5) 借鉴 ml-repro-audit 的数据泄漏和对比公平性清单。采用语法树检查调用和配置，未引入按字符串首次出现顺序判断数据泄漏的实现。
