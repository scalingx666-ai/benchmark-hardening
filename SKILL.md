---
name: benchmark-hardening
description: 给已有 benchmark 任务「变难」而**不改判定**——逐题分析 prompt 结构，按语义保持的扰动算子库（词面扰动 / 结构打散 / hard distractor / 嵌套契约）重写 instruction，并用不变量检查保证题目、数字、输出格式逐字存活。适用于 HuggingFace/本地 Harbor 任务集、MCQ 与 rubric 判分型 benchmark 的难度增强、鲁棒性评测、污染抵抗评估。
---

# Benchmark Hardening

把一个任务集的 prompt 变难，同时保证**验证路径完全不变**。

核心立场：难度不来自删信息，来自**读取成本**和**干扰**。任何改动都必须能证明「原题信息一条不少、答案键与判定脚本一字未动」。

## 什么时候用

- 用户要求「把这些 benchmark 变难 / 增加难度，但不要改验证」。
- 要做 prompt 鲁棒性评测（同一题的多档表述）。
- 要构造「抗 pattern-matching」的评测集。

不适用：任务本身没有可改写的自然语言（prompt 由模板在容器内生成）、判定依赖 prompt 原文哈希、判定 rubric 直接引用题面原文（如 HealthBench 的医生 rubric 指向对话里的具体句子）。

## 方法（每题都走这五步）

1. **读原题**，不要读上一轮的改写结果。版本叠加会让难度不可归因。
2. **分析结构**：块数、标题、表格块、证据段、问题段、输出格式句、数字密度、题内实体名单。
3. **按结构选算子**（见下表），不是按模板选。
4. **只用题内素材**造句：诱饵用该题的实体名，交叉引用指向该题自己的分段，不引入外部知识。
5. **过不变量检查**，任一条失败就不写出该变体。

## 算子与触发条件

| 算子 | 触发条件 | 作用 | 依据 |
|---|---|---|---|
| `lexical_noise` | 恒可用 | 同义词替换、缩写展开（doesn't / can't / to），保护字面量内不替换 | 词面扰动比句法扰动更稳定拉低分数 |
| `register_shift` | 有祈使句且句中无字面量 | `Rank X.` → `The analyst is asked to rank X.` | 去掉直接指令线索，保留命题 |
| `scatter_sections` | 块数 ≥ 5 | 非绑定块重排 + 段间交叉引用 | 结构打散，强制重组 |
| `table_restate` | 存在表格块 | **保留原表**，旁边加散文重述（同一张表，不是第二次测量） | 双表征增加扫描成本，字面量零损失 |
| `hard_distractors` | 题内实体 ≥ 3 | 用该题实体编 1–2 段「同批次、已撤稿、不参与本项」的邻近证据 | GSM-IC hard distractor；少量即塌陷 |
| `bury_deliverable` | 存在明确输出契约且非 front matter | 契约句**原样保留**，外包一层「评审提示」段落 | 契约不再单独成块，无法略读 |

组合规则：`hard` 档 1 个结构算子 + 1 个噪声算子；`adversarial` 档最多 2 个结构算子 + 2 个噪声算子。数字密度 > 40 的题不给表格算子。

## 不变量（硬性）

1. 输出格式句（`return only` / `json array` / `only this form` / `first line` …）逐字存在。
2. 数字、ID、文件路径、URL 的**多重集**不变（不是「出现过」，是数量一致）。
3. 正文不得缩短超过 10%。
4. `tests/`、`solution/`、`environment/` 一字节不动。
5. 改写后参考答案在确定性 scorer 上仍然达标（若上游有 scorer）。

## 用法

```bash
# 单题
python3 scripts/harden_task.py \
  --source /path/to/upstream/instruction.md \
  --out    /path/to/variant/instruction.md \
  --level  adversarial --id AB01-A

# 整个数据集（读 manifest 找上游原题）
python3 scripts/harden_dataset.py \
  --dataset /Users/max/codebase/rsi/hardened-bio-bench/dataset \
  --report  _v2_report.json
```

输出：改写后的 `instruction.md` + 每个变体的算子清单（写进报告的 `ops` 字段），失败项单列 `problems`。

## 反例（不要做）

- 给所有题插同一段 appendix —— 这是模板，不是变难。
- 把表格换成散文 —— 数据形态变了，等于换题。
- 改写输出契约措辞 —— 模型失败在格式而不是科学，测的东西变了。
- 在数字或标识符上做同义词替换。
- 叠加多轮改写 —— 难度不可归因，且会累积语义漂移。

## 参考

- `references/perturbations.md` — 九个算子的机制说明、触发边界、以及文献给出的量级警告。
- `references/invariants.md` — 四条不变量怎么查，以及实践中踩过的两个真实 bug（裸子串命中 `format`；契约句只有句首被保护）。

## 引用

- Brittlebench, arXiv:2603.13285 —— 扰动分类学；单类扰动即可翻转 63% 的模型排名。
- GSM-IC, arXiv:2302.00093 —— irrelevant context 使准确率大幅下降。
- The First Drop of Ink, arXiv:2605.10828 —— hard distractor 比例与性能的非线性关系。
- NoisyBench, arXiv:2601.07226 —— 随机文档 / 无关历史 / hard negative 三类噪声，最多掉 80%。
- Lexical & Syntactic Sensitivity, arXiv:2602.17316 —— 词面扰动比句法扰动更稳定有效。
- Reasoning Shift, arXiv:2604.01161 —— 长无关上下文让推理链缩短最多 65%。
