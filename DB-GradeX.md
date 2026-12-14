# DB-GradeX 系统完整技术文档

> **DB-GradeX** — 一个可解释、可审计、可迭代的数据库实训考试自动批改系统。
> 面向 MySQL `mygrades` 数据库的 SQL 实操考试，采用 **规则引擎 + LLM 语义评分 + 双通道执行校验（SQLite 沙箱 + MySQL 直连）+ RAG 知识库** 四维融合的混合批改策略。

---

## 一、系统总体架构

```mermaid
graph TB
    subgraph Frontend["前端 (Vite + React + TypeScript)"]
        Login["登录页"]
        Schema["Schema 智能"]
        Knowledge["RAG 知识库"]
        SqlPlayground["SQL 验证"]
        ExamUpload["试卷上传"]
        RefReview["参考答案审核"]
        AnsUpload["答案上传"]
        GradingLog["批改日志"]
        Results["成绩总览"]
        StudentDetail["学生详情"]
        Evaluation["评估分析"]
    end

    subgraph Backend["后端 (FastAPI + Python 3.10+)"]
        API["API 路由层"]
        Services["服务层"]
        Tasks["后台任务"]
    end

    subgraph Services
        AIGateway["AI 网关"]
        OnlineGrading["在线批改引擎"]
        OnlineRuntime["运行时状态管理"]
        ReviewWorkflow["审核工作流"]
        NovelService["新解法服务"]
        Execution["SQL 执行校验"]
        RAGKnowledge["RAG 知识库服务"]
        SQLExecution["MySQL 直连服务"]
    end

    subgraph External["外部依赖"]
        Qwen["通义千问 API"]
        DashScope["DashScope Embedding"]
        SQLite["SQLite 沙箱"]
        MySQL["MySQL 数据库"]
        ChromaDB["ChromaDB 向量库"]
    end

    subgraph Artifacts["制品存储 (文件系统)"]
        A00["00_bootstrap"]
        A01["01_schema"]
        A02["02_exam_parsed"]
        A03["03_reference_answers"]
        A04["04_teacher_reviewed"]
        A05["05_answer_parsed"]
        A06["06_alignment"]
        A07["07_grading"]
        A08["08_new_solutions"]
        A09["09_evaluation"]
        A10["10_consolidation"]
        ARAG["rag_knowledge"]
    end

    Frontend -->|HTTP/REST| API
    API --> Services
    Services --> Artifacts
    AIGateway --> Qwen
    RAGKnowledge --> DashScope
    RAGKnowledge --> ChromaDB
    Execution --> SQLite
    SQLExecution --> MySQL
```

### 1.1 技术栈

| 层级 | 技术 | 说明 |
|------|------|------|
| **前端** | Vite + React 18 + TypeScript | SPA，路由用 react-router-dom v6 |
| **后端** | FastAPI + Pydantic v2 | 异步 API，CORS 全开放（开发模式） |
| **AI** | 通义千问 (Qwen-Plus/Qwen-Turbo) | 参考答案生成、语义评分、新解法判定、AI 评语 |
| **Embedding** | DashScope text-embedding-v3 | RAG 知识库的向量化，1024维 |
| **向量数据库** | ChromaDB | 讲义知识块的持久化存储与语义检索 |
| **SQL 分析** | sqlglot + sqlparse | SQL 语法解析与 token 化 |
| **执行校验** | SQLite (内存沙箱) + MySQL (直连) | 双通道执行对比 |
| **PDF 解析** | pdfplumber | 讲义 PDF 文本提取 |
| **文本匹配** | rapidfuzz | 模糊字符串匹配 |
| **图分析** | networkx | Schema 关系图推断 |
| **数据处理** | pandas + openpyxl | Excel 读写与数据分析 |
| **HTTP** | httpx + tenacity | AI API 调用（含重试） |
| **配置** | pydantic-settings + .env | 环境变量管理 |

### 1.2 目录结构

```
DB-GradeX/
├── backend/app/           # 后端应用
│   ├── api/               # API 路由 (8个路由模块)
│   │   ├── ai.py          # AI 状态查询
│   │   ├── health.py      # 健康检查
│   │   ├── knowledge.py   # RAG 知识库管理
│   │   ├── review.py      # 参考答案审核
│   │   ├── review_novel.py# 新解法审核
│   │   ├── sql_execution.py# MySQL 直连执行
│   │   ├── ui_data.py     # 前端数据聚合 (17+端点)
│   │   └── upload.py      # 文件上传与批改任务
│   ├── core/              # 配置与日志
│   ├── models/            # Pydantic 数据模型
│   ├── services/          # 核心业务逻辑
│   │   ├── ai_gateway/    # AI API 网关 (多Provider支持)
│   │   ├── online_grading/# 在线批改引擎+执行校验
│   │   ├── online_runtime/# 运行时状态管理+专家记忆
│   │   ├── rag_knowledge/ # RAG 讲义知识库
│   │   ├── review_workflow/# 审核工作流+新解法
│   │   └── sql_execution/ # MySQL 直连执行器
│   └── tasks/             # 后台任务定义
├── frontend/src/          # 前端源码
│   ├── pages/             # 12个页面组件
│   ├── components/        # 共享组件 (NavShell)
│   ├── services/          # API 客户端 + 任务会话
│   └── types/             # TypeScript 类型
├── scripts/               # 流水线脚本 (Stage 1-6)
├── data/                  # 数据文件
│   ├── raw/               # 原始数据 (不可变)
│   ├── exams/             # A/B 试卷
│   ├── answers/           # 学生答案 (A/B分卷)
│   └── mygrade.sql        # MySQL 数据库 dump
└── artifacts/             # 流水线制品 (00-10 + 在线运行时)
    ├── 00_bootstrap/
    ├── 01_schema/
    ├── 03_reference_answers/
    ├── 04_teacher_reviewed/
    ├── online_runtime/    # 在线批改运行时
    ├── historical_snapshots/ # 历史批改快照
    └── rag_knowledge/     # RAG 向量库
```

---

## 二、完整工作流（10 阶段流水线）

系统采用 **10 阶段流水线** 的设计，每个阶段产出可审计的 JSON + Markdown 制品。

```mermaid
flowchart LR
    S1["Stage 1\n数据引导"] --> S2["Stage 2\nSchema 智能"]
    S2 --> SRAG["RAG\n知识库构建"]
    S2 --> S3["Stage 3\nAI 参考答案生成"]
    S3 --> S4["Stage 4\n教师审核确认"]
    S4 --> S5["Stage 5\n答案解析与对齐"]
    S5 --> S6["Stage 6\n混合批改引擎"]
    S6 --> S7["Stage 7\n新解法发现"]
    S7 --> S8["Stage 8\n评估与误差分析"]
    S8 --> S9["Stage 9\nWeb 全流程"]
    S9 --> S10["Stage 10\n个性化巩固"]

    style S1 fill:#e8f5e9
    style S2 fill:#e8f5e9
    style SRAG fill:#e0f7fa
    style S3 fill:#fff3e0
    style S4 fill:#fce4ec
    style S5 fill:#e3f2fd
    style S6 fill:#f3e5f5
    style S7 fill:#fff8e1
    style S8 fill:#e0f2f1
    style S9 fill:#fafafa
    style S10 fill:#e8eaf6
```

---

### Stage 1: 数据引导与清查 (Bootstrap)

**脚本**: [stage1_bootstrap.py](./scripts/stage1_bootstrap.py)
**制品目录**: `artifacts/00_bootstrap/`

#### 功能
1. **文件发现与复制**: 扫描 `data/` 目录，将遗留文件复制到标准化的 `data/raw/*` 子目录
2. **Schema 清查**: 解析 `mygrade.sql`，提取 CREATE TABLE 语句，统计表名、字段、主键、INSERT 行数
3. **试卷清查**: 解析 `.docx` 试卷文件，检测 A/B 卷标记位置
4. **答案清查**: 扫描学生 `.sql` 文件，统计编码格式、题号标注风格、A/B 卷线索
5. **成绩清查**: 读取教师 `.xlsx` 成绩文件，提取 sheet 结构

#### 技术要点
- **多编码自适应**: 依次尝试 `utf-8 → gb18030 → gbk → latin1` 解码学生 SQL 文件
- **DOCX 解析**: 直接用 `zipfile + xml.etree` 解析 Word XML，无需 python-docx 依赖
- **A/B 卷推断**: 根据教师名（梁晓雯/杨君萍）、学期（2021-2022-1/2022-2023-1）等关键词分类

#### 产出
```
artifacts/00_bootstrap/
├── data_inventory.json   # 机器可读清查报告
└── data_inventory.md     # 人类可读清查报告
```

---

### Stage 2: Schema 智能分析

**脚本**: [stage2_schema_intel.py](./scripts/stage2_schema_intel.py)
**制品目录**: `artifacts/01_schema/`

#### 功能
1. **DDL 深度解析**: 从 MySQL dump 中提取每张表的列定义、数据类型、主键、唯一键、索引、外键约束
2. **生成列识别**: 检测 `GENERATED ALWAYS AS (...)` 虚拟列（如 `classes.Period`、`classes.CourseID`）
3. **语义标签**: 为每个列打标签（`identifier`、`name_or_title`、`grading`、`time_period` 等）
4. **关系推断**: 通过 **列名匹配 + 数据类型兼容 + 值重叠率** 三重因子推断表间外键关系
5. **查询路径计算**: 基于 BFS 遍历推断的关系图，生成典型查询路径（如 `students → grades → classes → courses`）
6. **INSERT 数据采样**: 解析 INSERT 语句提取样本数据，用于关系推断中的值重叠校验

#### 关系推断算法（核心）

```
confidence = name_score + type_score + overlap_score

其中:
- name_score (0.35~0.55): 列名与目标表主键的匹配度
  - 精确匹配: 0.55
  - 前/后缀匹配: 0.45
  - 实体名包含: 0.40
  
- type_score (0.05~0.15): 数据类型族兼容性
  - 同族: 0.15
  - 异族: 0.05
  
- overlap_score (0.0~0.30): 列值与目标主键值的实际重叠率
  - ≥80%: 0.30
  - ≥50%: 0.25
  - ≥20%: 0.15

阈值: confidence ≥ 0.55 才保留
```

#### 产出
```
artifacts/01_schema/
├── schema_knowledge.json    # 完整 Schema 知识库 (供下游使用)
├── relationship_graph.json  # 关系图 (nodes + edges)
├── query_paths.json         # 典型查询路径
├── schema_report.md         # 人类可读报告
└── stage2_summary.md        # 阶段摘要
```

---

### RAG 讲义知识库构建

**服务**: [rag_knowledge/rag_knowledge.py](./backend/app/services/rag_knowledge/rag_knowledge.py)
**Embedding**: [rag_knowledge/embedding.py](./backend/app/services/rag_knowledge/embedding.py)
**API**: [knowledge.py](./backend/app/api/knowledge.py)
**前端**: [KnowledgeBasePage.tsx](./frontend/src/pages/KnowledgeBasePage.tsx)
**制品目录**: `artifacts/rag_knowledge/`

#### 架构流程

```mermaid
flowchart LR
    PDF["讲义 PDF\n2025《数据库高级实例教程》"] --> Extract["pdfplumber\n文本提取"]
    Extract --> Chunk["智能分块\n600字/块 100字overlap"]
    Chunk --> Embed["DashScope\ntext-embedding-v3\n1024维向量"]
    Embed --> Store["ChromaDB\n持久化存储\ncosine similarity"]
    Store --> Query["批改时\n语义检索 top-k"]
    Query --> Inject["注入 LLM\n评分 prompt"]
```

#### 分块策略

```python
def _chunk_pages(pages, chunk_size=600, overlap=100):
    # 1. 合并所有页面文本为统一文本
    # 2. 按段落分割（双换行 或 章节标题前换行）
    # 3. 逐段落积累到 buffer
    # 4. buffer 超过 chunk_size 时，生成一个 Chunk
    # 5. 保留末尾 overlap 字符作为下个块的开头
    # 6. 每个块记录：章节号、章节标题、所在页码范围、小节、标签
```

#### 章节与标签检测

- **章节检测**: 匹配 `第N章 xxx` 或 `第一章 xxx` 格式
- **节点检测**: 匹配 `3.5 JOIN连接查询` 格式
- **标签推断**: 根据文本内容自动标注知识主题（共 19 种标签）:
  `SELECT查询`、`JOIN连接`、`聚合分组`、`子查询`、`CTE`、`存储过程`、`自定义函数`、`游标`、`触发器`、`视图`、`索引`、`事务`、`JSON`、`层次模型`、`数据完整性`、`规范化`、`ER模型`、`数据类型`、`DML操作`、`DDL操作`

#### Embedding 调用

```python
# DashScope text-embedding-v3 API
# - 每批最多 10 条文本
# - 自动重试 (429限速 → 指数退避)
# - 批间 0.5s 冷却防限速
# - 支持自定义维度 (默认 1024)
```

#### 与批改流程的集成

`get_knowledge_summary_for_grading(question_text)` 在每道题批改时被调用：
1. 以题目文本为 query，从 ChromaDB 检索 top-4 相关知识块
2. 格式化为结构化背景文本（含章节来源、小节、相关度评分）
3. 注入 LLM 评分 prompt 的知识背景部分
4. 若 RAG 不可用 → 自动降级使用旧的静态 `lecture_knowledge.json`

#### API 端点

| 端点 | 方法 | 说明 |
|------|------|------|
| `/knowledge/status` | GET | 构建状态查询 (idle/building/done/error) |
| `/knowledge/stats` | GET | 统计信息：总块数、章节分布、标签频率 |
| `/knowledge/build` | POST | 触发后台构建 (支持 force 重建) |
| `/knowledge/chunks` | GET | 知识块列表 (可按章节过滤) |
| `/knowledge/search` | POST | 语义搜索 (query + top_k + chapter) |

#### 产出
```
artifacts/rag_knowledge/
├── chroma_db/             # ChromaDB 持久化向量库
├── chunks_cache.json      # 知识块缓存 (供前端浏览)
└── build_status.json      # 构建状态跟踪
```

---

### Stage 3: AI 参考答案生成

**脚本**: [stage3_ai_reference_builder.py](./scripts/stage3_ai_reference_builder.py)
**制品目录**: `artifacts/03_reference_answers/draft/`

#### 功能
1. **试卷解析**: 解析 `.docx` 试卷，按"试题A"/"试题B"标记分割，提取每道题的文本
2. **Schema 压缩**: 将完整 Schema 知识库压缩为 LLM 友好的紧凑格式
3. **AI 参考答案生成**: 为每道题调用通义千问生成完整的 `answer_pack`
4. **回退机制**: AI 失败时使用硬编码的备用参考答案

#### answer_pack 结构（每题生成一个）

```json
{
  "question_type": "query_join | proc_pagination | func_recursive_precourse | ...",
  "params": {"从题目提取的参数": "值"},
  "intent_explanation": "2-3句话深度解读题意",
  "knowledge_points": ["多表连接", "分组聚合", "HAVING筛选"],
  "primary_solution": {
    "sql": "SELECT ... FROM ... JOIN ... WHERE ...",
    "notes": "解题思路说明"
  },
  "equivalent_solutions": [
    {"sql": "用CTE的等价写法", "notes": "CTE替代子查询"},
    {"sql": "用EXISTS的等价写法", "notes": "EXISTS替代IN"}
  ],
  "wrong_examples": [
    {"example": "缺少中间表", "reason": "导致笛卡尔积"}
  ],
  "scoring_rubric": [
    {"criterion": "关联核心业务表与主键路径正确", "points": 3},
    {"criterion": "过滤条件完整", "points": 2},
    {"criterion": "聚合逻辑正确", "points": 2},
    {"criterion": "结果列与命名符合要求", "points": 2},
    {"criterion": "SQL可执行且结果正确", "points": 1}
  ],
  "validation": {"method": "执行结果对比", "checks": ["校验项"]},
  "ai_analysis": {"题目难度": "中等", "核心考察点": [...]}
}
```

#### Prompt 工程要点
- **System Prompt**: 设定为"15年MySQL教学经验的资深教师"角色
- **题型自适应**: 根据题目是否含"存储过程"/"函数"切换不同的评分细则模板
- **强制约束**: scoring_rubric 各项 points 之和必须等于 10
- **重试机制**: JSON 解析失败时自动追加"请只输出纯JSON"的纠正消息

---

### Stage 4: 教师审核工作流

**服务**: [review_workflow/service.py](./backend/app/services/review_workflow/service.py)
**前端**: [ReferenceReviewPage.tsx](./frontend/src/pages/ReferenceReviewPage.tsx)
**制品目录**: `artifacts/04_teacher_reviewed/`

#### 三级文件体系

```mermaid
flowchart LR
    Draft["draft/\n(AI生成草稿)"] -->|reset_working_copy| Working["working/\n(教师编辑中)"]
    Working -->|confirm_paper| Official["official/\n(教师确认版)"]
    Working -->|reset_working_copy| Draft
    Official -->|新一轮分析| Draft
```

| 文件类型 | 路径 | 说明 |
|----------|------|------|
| **Draft** | `03_reference_answers/draft/exam_{A|B}_reference.json` | AI 生成的原始草稿 |
| **Working** | `04_teacher_reviewed/working/exam_{A|B}_review.json` | 教师正在编辑的工作副本 |
| **Official** | `04_teacher_reviewed/official/exam_{A|B}_reference_official.json` | 教师确认的最终版 |

#### 审核状态机

```
draft_seeded → editing → confirmed
                  ↑         |
                  └─────────┘ (可重新编辑)
              reset_from_draft (可从草稿重置)
              novel_solution_added (新解法被追加)
```

#### MySQL 直连验证集成

当 MySQL 连接可用时，参考答案审核页自动增强：
- 页面顶部显示绿色 **"MySQL 已连接"** 状态指示灯
- 选中题目时自动执行参考 SQL，在审核面板中展示**数据库真实输出**
- 展示查询结果：行数 × 列数、执行耗时、数据表格预览（最多 50 行）
- 教师可手动重新执行，方便修改 SQL 后即时验证正确性

---

### Stage 5: 学生答案解析与对齐

**脚本**: [stage5_answer_parser.py](./scripts/stage5_answer_parser.py)
**在线服务**: [online_grading/service.py](./backend/app/services/online_grading/service.py) 中的 `parse_uploaded_answer()`

#### 5.1 SQL 文件分段

学生提交的 `.sql` 文件格式极其多样，系统采用 **三级降级策略** 分段：

```mermaid
flowchart TD
    Input["原始 .sql 文本"] --> C1{"含有2+个\n题目描述注释？"}
    C1 -->|是| M1["按描述性注释行分段\n(含中文字符≥2+且≥6字符)"]
    C1 -->|否| C2{"含有2+个\n显式题号标记？"}
    C2 -->|是| M2["按题号锚点分段\n(--N. / #N. / /*N.)"]
    C2 -->|否| C3{"含有2+个\n独立SQL语句？"}
    C3 -->|是| M3["按分号断句分段\n(过滤<30字符的片段)"]
    C3 -->|否| M4["整体作为单段"]
```

每个分段 (Segment) 包含：
- `segment_id`: 标识符 (seg_001, seg_002, ...)
- `explicit_question_no`: 显式题号 (如果能提取到)
- `raw_text`: 原始文本
- `sql_blocks`: 分号分割的 SQL 语句列表
- `sql_count`: SQL 语句数量

#### 5.2 A/B 卷推断

**规则推断**:
- A 卷线索: "梁晓雯"、"信息管理与信息系统"、"2021-2022-1"
- B 卷线索: "杨君萍"、"大数据管理与应用"、"2022-2023-1"

**AI 增强推断** (规则无法判定时):
- 将学生 SQL 前 2000 字符 + 两套试卷题目摘要发送给 Qwen-Turbo
- LLM 输出 `{paper: "A"|"B", confidence: 0.0~1.0, reason: "..."}`

**最终降级**: 如果都无法判定，对两套题分别做对齐，选择对齐得分更高的一套

#### 5.3 段-题对齐

对齐算法为每个 segment 与每道题计算匹配分数，采用 **多因子评分 + 贪心分配**：

| 因子 | 权重 | 说明 |
|------|------|------|
| 显式题号匹配 | +0.75 | segment 的 `explicit_question_no` == question_no |
| 题目文本匹配 | +0.3~0.6 | segment 中含有题目关键中文词的比例 |
| SQL 模式匹配 | +0.15~0.35 | 如 `CREATE PROCEDURE` 匹配存储过程题 |
| 关键词匹配 | +0.15/个 | 特定值如教师名、学期、课程名 |

**AI 增强对齐** (低置信对齐 ≥3 题时):
- 将所有 segment 摘要 + 题目列表发送给 Qwen-Turbo
- LLM 返回 `{alignments: [{segment_id, question_id, confidence}]}`
- 仅对 confidence ≥ 0.3 的映射生效，覆盖规则对齐中的低置信结果

---

### Stage 6: 混合批改引擎（核心）

**脚本**: [stage6_grading_engine.py](./scripts/stage6_grading_engine.py)
**在线服务**: [online_grading/service.py](./backend/app/services/online_grading/service.py) 中的 `grade_student()`

这是系统最核心的模块，对每道题采用 **四证据源** 独立评分后融合。

#### 6.1 评分架构

```mermaid
flowchart TD
    Input["学生 SQL 段"] --> R["规则引擎评分\n(rule_score)"]
    Input --> E["SQL 执行校验\n(SQLite + MySQL 双通道)"]
    Input --> L["LLM 语义评分\n(llm_score + RAG知识)"]
    
    R --> Merge["分数融合器\n(_merge_scores)"]
    E --> Merge
    L --> Merge
    
    Merge --> Final["最终分数\n+ 决策来源"]
    Final --> Novel{"新解法\n检测？"}
    Novel -->|是| Review["教师复核"]
    Novel -->|否| Output["写入结果"]
    Review --> Output
```

#### 6.2 规则引擎评分

**度量计算** (`compute_metrics`):

```python
@dataclass
class Metrics:
    syntax_ok: bool           # SQL 语法是否可解析 (sqlglot)
    table_coverage: float     # 学生使用的表 ∩ 参考答案的表 / 参考答案的表
    keyword_coverage: float   # 学生 SQL 中匹配的关键字 / 参考答案关键字
    best_similarity: float    # 与所有参考 SQL 的最大 Jaccard 相似度
    alignment_confidence: float  # 段-题对齐的置信度
```

**评分公式** (`score_from_metrics`):

```
ratio = 0.10 × syntax_ok 
      + 0.30 × table_coverage 
      + 0.25 × keyword_coverage
      + 0.25 × best_similarity
      + 0.10 × alignment_confidence

score = max_score × clamp(ratio, 0, 1)
```

**特殊惩罚**:
- syntax_ok == False → 最高 35% 分
- table_coverage < 0.3 且 keyword_coverage < 0.3 → 最高 25% 分

#### 6.3 SQL 执行校验（双通道）

**服务**: [online_grading/execution.py](./backend/app/services/online_grading/execution.py)

系统采用 **SQLite 沙箱 + MySQL 直连** 双通道执行校验。

##### 通道一：SQLite 沙箱（始终可用）

**沙箱构建流程**:
1. 从 `mygrade.sql` 提取 8 张核心表的 CREATE TABLE + INSERT 语句
2. 将 MySQL DDL 转写为 SQLite DDL（类型映射: INT→INTEGER, VARCHAR→TEXT 等）
3. 注册自定义函数模拟 MySQL 特有函数: `RAND()`, `YEAR()`, `TIMESTAMPDIFF()`, `CONCAT()`
4. 填充生成列数据 (`Period`, `CourseID` 从 `Classno` 中 substr 提取)
5. 沙箱文件缓存到 `artifacts/online_runtime/sandbox/mygrades.sqlite3`

**查询对比逻辑**:
```python
# 归一化: 排序 + 数值四舍五入到4位 + 字符串 strip
student_rows = sorted(normalize(student_result))
reference_rows = sorted(normalize(reference_result))

if student_rows == reference_rows:
    score = max_score  # 完全匹配 → 满分

# 部分匹配: Jaccard overlap
overlap = |student ∩ reference| / |student ∪ reference|
score = max_score × (0.3 + overlap × 0.55)
```

##### 通道二：MySQL 直连（配置启用时）

**服务**: [sql_execution/mysql_runner.py](./backend/app/services/sql_execution/mysql_runner.py)

连接真实 MySQL 数据库执行 SQL，获得完全兼容的结果集。

**MySQLRunner 功能**:
- 连接管理: 超时、字符集、autocommit
- 数据库重置: 从 dump 文件重建数据库（支持 DELIMITER 指令解析）
- SQL 执行: 支持查询和 DDL/DML
- 结果对比: `execute_and_compare()` — 执行学生 SQL + 参考 SQL，Jaccard 对比

**双通道合并策略** (`evaluate_answer_execution`):

```mermaid
flowchart TD
    SQLite["SQLite 沙箱\n结果"] --> Merge["合并决策"]
    MySQL["MySQL 直连\n结果"] --> Merge
    
    Merge --> C1{"MySQL\npassed?"}
    C1 -->|是| R1["采用 MySQL 满分\nengine=sqlite+mysql"]
    C1 -->|否| C2{"MySQL partial\n且分数更高?"}
    C2 -->|是| R2["采用 MySQL 分数"]
    C2 -->|否| C3{"MySQL failed\n但 SQLite passed?"}
    C3 -->|是| R3["降分处理\nmin(sqlite_score, 85%)"]
    C3 -->|否| R4["保持 SQLite 结果"]
```

##### 存储过程/函数题评估

不执行实际代码，改用静态检测：

```python
# proc_pagination 题的检查项
trace_checks = {
    "create_procedure": "create procedure" in sql,
    "has_limit":        "limit" in sql,
    "has_offset":       "offset" in sql,
    "has_case_or_if":   "case" in sql or "if " in sql,
}
# 按通过比例给分
score = max_score × (matched_checks / total_checks)
```

#### 6.4 LLM 语义评分

**模块**: [llm_grading.py](./scripts/llm_grading.py)

通过深度优化的 Prompt 让通义千问 (Qwen-Plus) 进行语义级别的批改。

**Prompt 结构**:
1. **System Prompt**: 设定为"10年经验的阅卷教师"，内嵌 8 个评分参考案例
2. **RAG 知识注入**: 调用 `get_knowledge_summary_for_grading()` 获取与当前题目最相关的知识片段
3. **评分框架**: 强制 5 步分析（理解题意→分析参考→分析学生→逐项打分→综合判定）
4. **等价写法规则**: 明确列举不应扣分的等价写法（JOIN ON vs USING, 子查询 vs CTE 等）
5. **严格 JSON 输出**: 要求输出包含 `analysis_steps`、`total_score`、`rubric_scores`、`is_novel_solution` 等

**LLM 返回结构**:
```json
{
  "analysis_steps": {
    "intent": "题意概括",
    "reference_logic": "参考答案逻辑路径",
    "student_logic": "学生答案逻辑路径",
    "key_differences": "关键差异"
  },
  "total_score": 7.5,
  "is_semantically_equivalent": false,
  "rubric_scores": [...],
  "confidence": 0.85,
  "is_novel_solution": false,
  "novel_reason": ""
}
```

#### 6.5 分数融合策略

**分数融合器** (`_merge_scores` + `fuse_scores`):

```mermaid
flowchart TD
    ExecPass{"执行校验\nPassed?"} -->|是| S1["final = max(rule, exec, llm, 90%)\n来源: execution_pass"]
    ExecPass -->|否| HasLLM{"LLM\n可用?"}
    HasLLM -->|否| S2["final = rule_score\n来源: rule"]
    HasLLM -->|是| EqCheck{"LLM判定\n语义等价?"}
    EqCheck -->|是且conf≥0.6| S3["final = max(rule, llm, 90%)\n来源: semantic_equivalent"]
    EqCheck -->|否| Fusion["加权融合\nalpha×rule + (1-alpha)×llm"]
    Fusion --> DivCheck{"分差 >\n30%满分?"}
    DivCheck -->|是| Bias["偏向高分方\nhigher × 0.88~0.92"]
    DivCheck -->|否| S4["final = fused\n来源: rule_llm_fusion"]
    Bias --> S4
    
    S4 --> ExecAdj{"执行校验\npartial/failed?"}
    ExecAdj -->|partial| Adj1["final = max(final, exec_score)"]
    ExecAdj -->|failed| Adj2["final = max(exec, min(final, 80%))"]
    ExecAdj -->|skipped| NoAdj["保持不变"]
```

**动态权重调节**:
| 条件 | alpha (规则权重) | 说明 |
|------|-----------------|------|
| LLM conf ≥ 0.8 且分差 < 20% | 0.40 | 两者一致，稍信任 LLM |
| LLM conf ≥ 0.6 | 0.50 | 均分权重 |
| LLM conf < 0.4 | 0.65 | LLM 不确定，信任规则 |

**安全机制**:
- 两者均 ≤ 10% → 封顶 10%（防止误判给高分）
- 分差大时偏向高分方（LLM 倾向于给低分是已知偏差）

#### 6.6 新解法检测与教师复核

**触发条件** (需同时满足):
- 学生 SQL 不为空, 状态为 correct 或 partial
- 语法可解析, table_coverage ≥ 0.6, keyword_coverage ≥ 0.5
- 执行校验未 failed
- best_similarity < 0.35（与所有参考答案差异大）或 LLM 标记为 `is_novel_solution`

**AI 新解法判定** (`llm_judge_novel_solution`):
- 专门的 Prompt 让 LLM 判断是否"语义等价但实现策略不同"
- 返回 `{is_equivalent, is_novel, novelty_type, confidence}`
- 仅当 `is_equivalent && is_novel && confidence ≥ 0.7` 才确认

**教师复核流程**:
```mermaid
sequenceDiagram
    participant Engine as 批改引擎
    participant Task as 后台任务
    participant Teacher as 教师 (Web UI)
    
    Engine->>Task: 发现需复核的答案
    Task->>Task: status = waiting_review
    Task->>Task: blocked_by_review = true
    Task-->>Teacher: 弹出复核卡片
    Teacher->>Task: 提交教师评分 + 是否纳入等价解
    Task->>Engine: 返回 decision
    Engine->>Engine: 采用教师分数, confidence=1.0
    alt 教师批准为等价解
        Engine->>ReviewWorkflow: 追加到 equivalent_solutions
    end
```

#### 6.7 专家记忆机制

**服务**: [online_runtime/expert_scores.py](./backend/app/services/online_runtime/expert_scores.py)

教师审核过的新解法会被持久化记忆：

```python
# SQL 指纹提取:
tokens = re.findall(r"[a-zA-Z_]+|\d+", sql.lower())
# 去除停用词 (select, from, where, and, or, ...)
fingerprint = {t for t in tokens if t not in STOP_WORDS}

# 匹配时计算 Jaccard 相似度:
similarity = |fingerprint_A ∩ fingerprint_B| / |fingerprint_A ∪ fingerprint_B|
# threshold ≥ 0.70 → 自动复用教师分数
```

- 存储到 `artifacts/online_runtime/expert_scores.json`
- 每次匹配成功自动递增 `match_count`
- 免去教师对相似答案的重复审核

#### 6.8 AI 评语生成

每道题批改完成后，自动生成中文评语：

1. **结构化评语** (`_generate_ai_comment_from_data`): 基于得分率、扣分点、改进建议拼接
2. **LLM 增强评语** (`_generate_ai_comment_via_llm`): 调用 Qwen-Turbo 生成 ≤80 字的自然语言评语
3. **降级策略**: LLM 失败时自动降级到结构化评语

---

### Stage 7-10: 评估、UI 与巩固

#### Stage 7-8: 评估与误差分析

系统自动计算的评估指标:
```python
metrics = {
    "mae":     平均绝对误差,          # |model_score - teacher_score|
    "rmse":    均方根误差,
    "bias":    系统偏差 (正=偏高),
    "within5": 5分以内的比例,
    "within10":10分以内的比例,
}
```

#### Stage 9: Web 全流程

**12 个页面组件**:

| 页面 | 路由 | 功能 |
|------|------|------|
| LoginPage | `/` | 登录 + 演示状态重置 |
| SchemaPage | `/schema` | 展示 Schema 知识库 + SVG ER 图 |
| KnowledgeBasePage | `/knowledge` | RAG 知识库管理：构建/浏览/搜索 |
| SqlPlaygroundPage | `/sql-playground` | SQL 编辑器 + MySQL 执行 + 结果表格 |
| ExamUploadPage | `/exam-upload` | 上传试卷 + 触发 AI 分析 |
| ReferenceReviewPage | `/reference-review` | 逐题审核参考答案 + MySQL 验证 |
| AnswerUploadPage | `/answer-upload` | 上传学生答案 + 触发批改 |
| GradingLogPage | `/grading-log` | 批改日志实时查看 |
| ResultsOverviewPage | `/results` | 成绩总览 + 按题统计 |
| StudentDetailPage | `/student/:id` | 单个学生详细批改结果 |
| EvaluationPage | `/evaluation` | 模型 vs 教师分数对比 |
| DashboardPage | 未启用 | 系统仪表板 (预留) |

#### Stage 10: 个性化巩固练习

**实现**: [ui_data.py](./backend/app/api/ui_data.py) 中的 `ui_student_consolidation()`

为每个学生根据薄弱点自动生成个性化练习:

1. **识别薄弱题**: 得分率 < 70% 的题目
2. **提取知识点**: 从 rubric_scores 中未命中的评分项 + 从 analysis_steps 推断
3. **LLM 生成练习**: 发送学生具体失分情况给 Qwen-Plus，生成 2 道综合练习题
4. **模板引擎降级**: LLM 不可用时，从 7 个预置模板中按知识点重叠度匹配
5. **执行校验**: 生成的参考 SQL 必须在 SQLite 沙箱中通过执行验证
6. **缓存**: 通过校验的练习缓存到 `artifacts/10_consolidation/`

---

## 三、后端 API 接口清单

### 3.1 路由汇总

| 路由模块 | 前缀 | 主要端点 |
|----------|------|----------|
| health | - | `GET /health` |
| ai | - | `GET /ai/status`, `POST /ai/chat` |
| knowledge | `/knowledge` | 知识库 build/status/search/chunks/stats |
| sql_execution | `/sql` | MySQL execute/verify/reset/databases |
| ui_data | `/ui` | Schema/参考答案/成绩/评估等 17+ 端点 |
| upload | `/upload` | 文件上传/批改/任务管理等 13 个端点 |
| review | - | 参考答案审核 CRUD |
| review_novel | - | 新解法审核 CRUD |

### 3.2 核心端点

#### 文件上传
```
POST /upload/exam          上传试卷 (.docx/.pdf)
POST /upload/answers       上传单个学生答案 (.sql)
POST /upload/answers/batch 批量上传学生答案
POST /upload/scores        上传教师成绩 (.xlsx)
```

#### 批改流程
```
POST /upload/exam/analyze              触发 AI 参考答案生成 (后台异步)
POST /upload/grade?paper=A|B           触发批改 (后台异步)
GET  /upload/tasks/{task_id}           查询任务状态
GET  /upload/grade/latest?paper=A|B    最新批改任务状态
POST /upload/tasks/{id}/expert/score   教师提交专家评分
POST /upload/tasks/{id}/novel/approve  批准新解法
POST /upload/tasks/{id}/novel/reject   拒绝新解法
```

#### MySQL 直连
```
GET  /sql/databases       MySQL 连接状态
POST /sql/execute         执行 SQL (最多500行)
POST /sql/verify          对比学生SQL与参考SQL
POST /sql/reset           重置数据库到初始状态
```

#### RAG 知识库
```
GET  /knowledge/status    构建状态
GET  /knowledge/stats     统计信息
POST /knowledge/build     触发构建
GET  /knowledge/chunks    知识块列表
POST /knowledge/search    语义搜索
```

#### 数据查询
```
GET /ui/schema                         Schema 知识库
GET /ui/reference/available            可用参考答案列表
GET /ui/results/summary                成绩总览
GET /ui/results/students/{id}          学生批改详情
GET /ui/score-comparison               模型 vs 教师对比
GET /ui/evaluation                     评估指标
GET /ui/grading-log/{paper}            批改日志
GET /ui/students/{id}/consolidation    个性化巩固练习
```

### 3.3 异步任务机制

后台任务采用 **线程 + 内存字典** 的轻量方案:

```python
_tasks: dict[str, dict[str, Any]] = {}        # task_id → 任务状态
_task_controls: dict[str, dict[str, Any]] = {} # task_id → 控制信号 (Event)

# 任务状态流转
queued → running → (waiting_review ↔ running) → done | error
```

**Review 阻塞机制**: 当发现需教师复核的答案时:
1. 创建 `threading.Event`
2. 设置 `task.blocked_by_review = True`
3. 调用 `review_event.wait()` 阻塞批改线程
4. 前端轮询发现 blocked 状态，弹出复核 UI
5. 教师提交后，`review_event.set()` 唤醒批改线程

---

## 四、AI 网关设计

**服务**: [ai_gateway/service.py](./backend/app/services/ai_gateway/service.py)

### 4.1 多 Provider 支持

```python
class Settings:
    llm_provider: str = "deepseek"     # deepseek | openai | qwen
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_model: str = "deepseek-chat"
    llm_api_key: str = ""              # 通用 key
    deepseek_api_key: str = ""         # Provider 专用 key
    openai_api_key: str = ""
    qwen_api_key: str = ""
```

API Key 解析优先级: `llm_api_key` > Provider 专用 key

### 4.2 健壮的 JSON 解析

`chat_json()` 函数使用 4 级降级策略解析 LLM 响应:

```
1. 查找 ```json ... ``` 代码块
2. 查找 ``` ... ``` 代码块
3. 查找最外层 { ... } 或 [ ... ] (支持嵌套引号)
4. 直接 json.loads() 整个文本
```

解析失败时自动追加纠正消息重试 (最多 retries_on_parse_fail 次)

### 4.3 重试策略

使用 `tenacity` 库的指数退避重试:
- 最多 3 次
- 退避: 2s, 4s, 8s (上限 15s)
- 仅对 429/5xx 和网络错误重试
- 4xx 客户端错误不重试

### 4.4 无 Key 降级

未配置 API Key 时，系统不会崩溃:
- `/ai/chat` 返回安全占位响应
- `chat_json()` 返回 None，上层逻辑回退到规则评分
- 整个流程可在无 AI 的情况下跑通（仅规则引擎评分）

---

## 五、运行时状态管理

**服务**: [online_runtime/service.py](./backend/app/services/online_runtime/service.py)

### 5.1 Per-Paper 状态注册表

每张试卷 (A/B) 独立维护状态:

```python
state_registry = {
    "A": {
        "display_source": "historical" | "online",
        "historical_snapshot_ref": {...},
        "pending_online_batch": {...},
        "active_online_batch": {...},
        "activated_at": "2026-04-19T...",
    },
    "B": { ... }
}
```

### 5.2 数据展示来源切换

```
historical: 从 artifacts/historical_snapshots/ 读取预存结果
online:     从 artifacts/online_runtime/{paper}/results/ 读取在线批改结果
```

批改完成后自动 `activate_online_batch()` → 切换 display_source 为 online

### 5.3 文件存储布局

```
artifacts/online_runtime/
├── system_state_registry.json   # 全局状态
├── expert_scores.json           # 专家评分记忆
├── sandbox/
│   └── mygrades.sqlite3         # SQLite 沙箱
├── A/
│   ├── 07_grading/              # A卷批改结果 (per-student JSON)
│   ├── 06_alignment/            # A卷对齐结果
│   ├── 05_answer_parsed/        # A卷解析后答案
│   ├── answers/                 # A卷上传答卷
│   │   ├── pending/
│   │   └── archive/
│   ├── upload_index.json
│   └── latest_grading_log.json
├── B/
│   └── ...                      # B卷同构
└── rag_knowledge/
    ├── chroma_db/               # ChromaDB 向量库
    ├── chunks_cache.json
    └── build_status.json
```

---

## 六、演示重置机制

**服务**: [demo_reset.py](./backend/app/services/demo_reset.py)

登录时触发 `reset_b_demo_state()`，仅重置 B 卷相关数据：
1. 清除 B 卷的 AI 参考答案草稿
2. 清除 B 卷的教师审核中 / 已确认文件 (含版本文件)
3. 清除 B 卷的在线批改结果 (07_grading, 06_alignment, 05_answer_parsed)
4. 清除 B 卷的上传索引和批改日志
5. 清除专家评分记忆

这确保每次登录都能从头演示完整的 B 卷 "上传→分析→审核→批改→查看" 流程。A 卷数据保持不变，可直接在成绩总览和成绩分析页面查看完整结果。

---

## 七、关键设计决策与工程亮点

### 7.1 四维融合评分
规则引擎（快速、可解释）+ SQL 执行校验（精确、客观，SQLite 兜底 + MySQL 精准）+ LLM 语义评分（灵活、理解能力强）+ RAG 知识注入（教学上下文感知）四者互补，避免单一评分源的盲区。

### 7.2 人机协同
系统不追求完全自动化，而是在关键不确定点主动请求教师介入:
- 新解法: 系统检测到但无法确定是否正确的新写法
- 低置信: 规则分与 AI 分差异过大
- 对齐失败: 无法确定学生回答的是哪道题

### 7.3 制品可审计
每个阶段的输入输出都以 JSON + Markdown 持久化到 `artifacts/`，支持:
- 溯源: 查看某个学生某道题的完整批改推理链
- 复现: 重新运行任意阶段
- 改进: 基于错误案例优化评分策略

### 7.4 渐进增强
系统在无 AI API 的情况下也能运行（纯规则评分），AI 是增强而非门槛。同样，MySQL 直连、RAG 知识库都是可选增强项。

### 7.5 等价解自动扩充
教师确认的新解法会自动追加到参考答案的 `equivalent_solutions`，使后续相同写法的学生自动获得正确评分，减少教师重复审核。

### 7.6 双通道执行互补
SQLite 沙箱确保无需外部依赖即可运行执行校验；MySQL 直连提供完全兼容的执行环境。两者结果智能合并：MySQL 通过则信任 MySQL，MySQL 失败但 SQLite 通过则降分处理。

---

## 八、在线批改验证

### A 卷批改

A 卷已通过在线系统完成全量批改。由于 A 卷包含的学生答卷数量较多，整体批改耗时较长（每份答卷需经过题号对齐、规则评分、LLM 语义评分、执行对比等多个环节），因此提前完成了在线批改。批改结果已同步至成绩总览和成绩分析页面，可在系统中查看完整的逐题评分、AI 评语和误差分析数据。

### B 卷演示

B 卷保留用于现场演示完整的在线批改流程：

1. **上传试卷** → AI 自动分析生成参考答案
2. **审核参考答案** → 教师逐题验证 + MySQL 执行验证
3. **上传答卷** → 选择 B 卷，拖拽上传学生 SQL 文件
4. **实时批改** → 批改日志页面实时展示评分过程
5. **教师参与** → AI 遇到不确定答案时弹出专家打分面板
6. **结果查看** → 成绩总览 + 误差分析

---

## 九、数据流全链路追踪

以一个完整的在线批改流程为例:

```mermaid
sequenceDiagram
    participant T as 教师
    participant FE as 前端
    participant API as FastAPI
    participant BG as 后台线程
    participant AI as 通义千问
    participant EMB as DashScope
    participant DB as SQLite沙箱
    participant MY as MySQL
    participant FS as 文件系统

    T->>FE: 1. 上传试卷 (.docx)
    FE->>API: POST /upload/exam
    API->>FS: 保存到 data/exams/
    
    T->>FE: 2. 点击"AI分析"
    FE->>API: POST /upload/exam/analyze?paper=B
    API->>BG: 启动分析线程
    BG->>FS: 检查 schema_knowledge.json
    BG->>AI: 逐题生成 answer_pack
    BG->>FS: 写入 03_reference_answers/draft/
    BG->>FS: 重置 04_teacher_reviewed/working/
    
    T->>FE: 3. 审核参考答案
    FE->>API: GET /review/papers/B
    FE->>API: POST /sql/execute (验证参考SQL)
    API->>MY: 执行参考SQL
    MY-->>FE: 返回结果集表格
    T->>FE: 编辑 + 确认
    FE->>API: POST /review/papers/B/confirm
    API->>FS: 写入 official/ (版本化)
    
    T->>FE: 4. 上传学生答案 (.sql)
    FE->>API: POST /upload/answers/batch
    API->>FS: 暂存到 pending_uploads/
    
    T->>FE: 5. 点击"开始批改"
    FE->>API: POST /upload/grade?paper=B
    API->>BG: 启动批改线程
    
    loop 每个学生
        BG->>FS: 读取学生 SQL
        BG->>BG: 多编码解码 + 分段
        BG->>AI: AI 对齐 (低置信时)
        BG->>BG: 规则引擎评分
        BG->>DB: SQLite 执行校验
        BG->>MY: MySQL 执行校验 (可用时)
        BG->>EMB: RAG 检索相关知识
        BG->>AI: LLM 语义评分 (含RAG知识)
        BG->>BG: 四证据融合
        
        alt 发现需复核答案
            BG-->>FE: 弹出复核卡片
            T->>FE: 教师评分
            FE->>API: POST /tasks/{id}/expert/score
            BG->>BG: 采用教师分数
        end
        
        BG->>AI: 生成 AI 评语
        BG->>FS: 保存批改结果
    end
    
    BG->>FS: 保存批次日志
    BG->>FS: 激活在线展示
    
    T->>FE: 6. 查看成绩
    FE->>API: GET /ui/results/summary
    FE->>API: GET /ui/score-comparison
    FE->>API: GET /ui/evaluation
```

---

## 十、配置信息

当前 `.env` 配置:
```env
LLM_PROVIDER=qwen
LLM_MODEL=qwen-plus
LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1

MYSQL_ENABLED=true
MYSQL_HOST=localhost
MYSQL_PORT=3306
MYSQL_DATABASE=mygrades
```

关键依赖 ([pyproject.toml](./pyproject.toml)):
- `pdfplumber>=0.11.0` — PDF 文本提取
- `chromadb>=0.5.0` — 向量存储与检索
- `pymysql>=1.1.1` — MySQL 直连
- `cryptography>=43.0.0` — MySQL 认证支持
- `sqlparse + sqlglot` — SQL 解析
- `rapidfuzz` — 模糊匹配
- `httpx + tenacity` — API 调用与重试
