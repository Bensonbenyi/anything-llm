> 所属：[AnythingLLM RAG 评测方案](../README.md) ｜ 上一章：[第 7 章 版本对比实验（特性优化 → 性能提升量化）](07-version-comparison.md) ｜ 下一章：[第 9 章 实施路线图、里程碑与交付物](09-roadmap-deliverables.md)

---

## 第 8 章 评测自动化与回归测试

> 评测的价值在于"持续"。一次性报告只能证明"某个版本还行"，只有把它变成 CI 门禁与夜间巡检，才能防止"改 A 功能悄悄弄坏了 B 场景"。本章设计三层自动化，并给出与仓库现有 CI（`run-tests.yaml` / `lint.yaml`）无缝衔接的落地方案。

### 8.1 现状与目标

- **现有 CI**：`.github/workflows/run-tests.yaml` 在 PR（改 `server/**` 或 `collector/**`）时跑 `yarn setup:envs && yarn prisma:setup && yarn test`（根 `jest`，当前约 100 个测试文件）；`lint.yaml` 跑 lint。
- **缺口**：没有"RAG 质量"这一层——单测再绿，也不能保证检索变差/回答变差。
- **目标**：在不动现有单测体系的前提下，**新增一条独立的评测流水线**，实现三层自动化：

| 层级 | 触发时机 | 内容 | 耗时/成本 | 归入 |
|---|---|---|---|---|
| **T1 单测层** | 每次 PR | 评分器纯函数、指标计算、tracing 契约 | 秒级、0 成本 | 现有 `yarn test` |
| **T2 快速回归层** | 每次 PR（改动 RAG 相关路径时） | 小语料 + 确定性指标 + 少量 LLM-judge 抽检 | 分钟级、低 | 新 workflow |
| **T3 全量回归层** | 夜间 / 发版前 | 大语料 + 全量 LLM-judge + 性能压测 | 十分钟+、中高 | 新 workflow（nightly） |

### 8.2 与现有 jest 体系的关系（关键，避免把 CI 拖慢）

- 根 `jest.config.cjs` 的 `testPathIgnorePatterns` 仅忽略 `node_modules`，会把所有 `__tests__/**/*.js` 都跑。
- **因此**：慢的评测脚本（会调 LLM/embedding、灌库）**绝不能**放在 `__tests__` 下，否则 `yarn test` 会变慢且要求外部 API。
- 分工：
  - **T1 纯函数**（`recallAtK`、`ndcgAtK`、`isRefusal`、`aggregate` 等）放在 `server/__tests__/evals/`，随 `yarn test` 秒级跑。
  - **T2/T3 评测 harness** 放 `evals/harness/`，用独立命令 `node evals/harness/run.js --suite=quick` 执行，不进 `yarn test`。

### 8.3 T1：评分器与埋点的单元测试

确定性评分器是"评测系统的地基"，必须像业务代码一样有单测（这本身也是面试加分项——证明你连"评测工具"都做了测试）。

```js
// server/__tests__/evals/retrieval.test.js
const { recallAtK, ndcgAtK, mrr, hitAtK } = require("../../../../evals/evaluators/retrieval");

describe("retrieval metrics", () => {
  const gold = new Set(["c1", "c2"]);
  it("recall@k counts hits over gold size", () => {
    expect(recallAtK(["c1", "x", "c2"], gold, 2)).toBeCloseTo(0.5);
    expect(recallAtK(["c1", "c2", "x"], gold, 2)).toBeCloseTo(1.0);
  });
  it("hit@k is 1 if any gold in top-k", () => {
    expect(hitAtK(["x", "c1"], gold, 1)).toBe(0);
    expect(hitAtK(["x", "c1"], gold, 2)).toBe(1);
  });
  it("mrr uses first relevant rank", () => {
    expect(mrr(["x", "c2", "c1"], gold)).toBeCloseTo(1 / 2);
  });
  it("ndcg penalizes relevant items ranked lower", () => {
    const perfect = ndcgAtK(["c1", "c2"], gold, 2);
    const worse = ndcgAtK(["x", "c1", "c2"], gold, 2);
    expect(perfect).toBeCloseTo(1.0);
    expect(worse).toBeLessThan(perfect);
  });
  it("empty gold yields 0 (no false credit)", () => {
    expect(recallAtK(["c1"], new Set(), 3)).toBe(0);
  });
});
```

**埋点契约测试**（T1 层，保证 tracing 不改变行为且有必需属性）：
- mock tracer，断言 `withSpan` 在 `EVAL_TRACING_ENABLED!=="true"` 时**直通**（返回 fn 结果、无额外开销）。
- 断言开启时 `performSimilaritySearch` 包装后仍返回原结构（`contextTexts/sources/message` 不变）——**行为等价性**是埋点可上线的底线。
- 断言脱敏：span 属性中不含 API Key、不含超长全文。

### 8.4 T2/T3：评测回归与质量门禁

#### 8.4.1 基线快照（Baseline Snapshot）

每次"正式基线"产出一份冻结快照（与语料/题集/模型指纹绑定）：

```json
{
  "snapshot_id": "baseline-2026-12-02",
  "corpus_id": "multi-domain-8-v1",
  "dataset_version": "rag-eval-v1",
  "config": { "topN": 4, "similarityThreshold": 0.25, "vectorSearchMode": "default", "chunkSize": 500 },
  "embedding_model": "Xenova/bge-small-zh-v1.5",
  "llm_model": "glm-5.3-flash",
  "metrics": {
    "recall_at_4": 0.72, "ndcg_at_4": 0.66, "context_recall": 0.78,
    "faithfulness": 0.86, "correctness": 0.75, "refusal_accuracy": 0.91,
    "over_refusal_rate": 0.08, "ttft_p95_ms": 2400, "e2e_p95_ms": 12000
  }
}
```

#### 8.4.2 门禁规则（Gate Rules）

回归判定不是"任意指标下降就 fail"，而是"关键指标显著下降超过容差才 fail"。容差吸收评测随机噪声：

| 指标 | 方向 | 容差 ε | 判定 |
|---|---|---|---|
| nDCG@4 / Recall@4 | 越高越好 | 绝对 0.03 | 下降 > ε 且统计显著 → FAIL |
| Context Recall | 越高越好 | 绝对 0.03 | 同上 |
| Faithfulness | 越高越好 | 绝对 0.03 | 同上 |
| Correctness | 越高越好 | 绝对 0.03 | 同上 |
| 拒答正确率 | 越高越好 | 绝对 0.05 | 同上 |
| 过度拒答率 | 越低越好 | 绝对 0.05 | 上升 > ε 且显著 → FAIL |
| TTFT P95 / E2E P95 | 越低越好 | +15% | 上升 > 15% 且显著 → WARN/FAIL |
| 硬错误率（异常/空堆栈） | 越低越好 | 0 | 任何新增硬错误 → FAIL |

```js
// evals/harness/gate.js（示意）
function evaluateGate({ baseline, current, stats }) {
  const fails = [];
  for (const [key, rule] of Object.entries(GATE_RULES)) {
    const delta = current.metrics[key] - baseline.metrics[key];
    const worse = rule.direction === "up" ? -delta : delta; // 正值=变差
    if (worse > rule.epsilon && stats.isSignificant(key)) {
      fails.push({ key, baseline: baseline.metrics[key], current: current.metrics[key], delta, rule });
    }
  }
  return { pass: fails.length === 0, fails };
}
```

> **"显著"与"容差"并用**：只看容差会把噪声当回归；只看显著性会把微小但真实的退化放过。企业级门禁两者都要。样本量小的切片（如 T7）只降级为 WARN，不阻断合并。

#### 8.4.3 快 vs 全（Suite 分层）

| Suite | 语料 | 题量 | 评分 | 用途 |
|---|---|---|---|---|
| `quick` | corpus-full | regression-smoke（约 100） | 确定性指标全量 + LLM-judge 抽 10 题 | PR 门禁（快） |
| `full` | corpus-full | Hidden 200 + Regression-full 600 | 全部 LLM-judge + 性能压测 | nightly（全） |

### 8.5 GitHub Actions 集成（新 workflow 示例）

参照现有 `run-tests.yaml` 的结构与 Node 24 环境，新增 `rag-eval.yaml`：

```yaml
name: RAG eval regression
on:
  pull_request:
    paths: ["server/utils/chats/**", "server/utils/vectorDbProviders/**", "server/utils/TextSplitter/**", "evals/**"]
  schedule:
    - cron: "0 3 * * *"        # 每晚全量（T3）
  workflow_dispatch: {}         # 手动触发

jobs:
  quick-eval:
    if: github.event_name == 'pull_request'
    runs-on: ubuntu-latest
    timeout-minutes: 30
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with: { node-version: '24' }
      - name: Install deps
        run: yarn install --frozen-lockfile && cd server && yarn install --frozen-lockfile
      - name: Setup env & prisma
        run: yarn setup:envs && yarn prisma:setup
      - name: Warm reranker/embedding cache
        uses: actions/cache@v4
        with: { path: server/storage/models, key: rerank-model-v1 }
      - name: Run quick eval
        env:
          OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}   # 或改用本地 Ollama
          PHOENIX_COLLECTOR_ENDPOINT: ${{ secrets.PHOENIX_ENDPOINT }}
          EVAL_TRACING_ENABLED: "true"
        run: node evals/harness/run.js --suite=quick --variant=pr
      - name: Gate check
        run: node evals/harness/gate.js --baseline evals/baselines/baseline.json --current evals/reports/latest.json
      - name: Upload report
        if: always()
        uses: actions/upload-artifact@v4
        with: { name: rag-eval-report, path: evals/reports/ }
```

> **成本控制要点**：PR 只跑 `suite=quick`（regression-smoke 约 100 题，LLM-judge 仅抽检），把 token 成本压到可接受；全量 LLM-judge 与压测放 nightly。若不便在 CI 用云 API，可用本地 Ollama + 本地 embedding（仓库已支持 `EmbeddingEngines/ollama`、`localAi` 等）实现零外部依赖回归。

### 8.6 触发矩阵

| 触发 | T1 单测 | T2 quick | T3 full | 说明 |
|---|---|---|---|---|
| 改评分器/指标函数 | ✅ 必跑 | — | — | `yarn test` |
| 改检索路径（chats/vectorDb/TextSplitter） | ✅ | ✅ | — | PR 门禁 |
| 普通前端/无关改动 | ✅（如涉及） | — | — | 不触发评测，省成本 |
| 合并到主干 | ✅ | — | ✅ | 主干质量守护 |
| 夜间 | — | — | ✅ | 趋势巡检 |
| 发版前 | ✅ | ✅ | ✅ | 发布门禁 |

### 8.7 "评测的稳定性"（Flaky 治理）

评测比单测更容易 flaky（LLM 非确定性、并发、浮点）。治理手段：

1. **确定性优先**：能用确定性评分器的不上 LLM-judge；LLM 一律 `temperature=0`。
2. **多次取多数**：关键判定用 3 次采样多数投票（majority vote），减少单次抖动。
3. **固定种子/环境**：固定 `topN/threshold/chunk` 配置；评测机独占，避免 CPU 争抢影响时延。
4. **重试而非盲信**：单题异常（网络/超时）允许 1 次重试，仍失败记为 error（不等于答错），error 率纳入门禁（超过阈值即 FAIL，防止"用报错逃避评分"）。
5. **隔离**：每个 variant 独立命名空间/独立 DB，避免上一轮残留污染下一轮。
6. **区分 error 与 wrong**：异常 ≠ 答错，二者分开统计（error 率高是工程问题，wrong 率高是质量问题），报告分别列示。

### 8.8 评测报告与趋势

- 每次 run 产出 `evals/reports/<variant>__<commit>.md/json`：含第 7.5 的三张表 + 与基线 diff + 失败样例（题号、期望、实际、检索到的 chunk）。
- PR 评论自动贴"门禁结论 + 关键指标 diff 表"（用 `gh api` 或 action 评论），让评审一眼看到"这次改动有没有把质量弄坏"。
- 趋势：把每次 nightly 的指标写回 Phoenix 或时序存储，画指标随 commit 的漂移曲线，提前发现"温水煮青蛙"式退化。

