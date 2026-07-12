# 车险知识库

本目录保存车险 AI 智能助手的可版本化知识源。知识按内容类型组织，使用场景、保司、字段名、版本和生效时间由文档 metadata 描述。

```text
knowledge-base/
├── raw/                         # 待整理、待脱敏的原始资料
├── quote-rules/                 # 报价规则
│   ├── common/                  # 通用报价规则
│   └── carriers/                # 各保司专属规则
├── product-requirements/        # 产品需求与投保约束
│   ├── common/
│   └── carriers/
├── carrier-fields/              # 保司请求/返回字段说明
│   ├── common/
│   └── carriers/
├── failure-reasons/             # 脱敏、归一化的历史失败原因
│   ├── common/
│   └── carriers/
├── faq/                         # 车险购买问答知识
├── plan-templates/              # 报价方案与保障组合模板
├── schema/                      # metadata schema 与分类枚举
├── manifests/                   # 知识来源、版本及导入清单
├── examples/                    # 知识文档示例和模板
└── generated/                   # 切片等可再生中间产物，不作为知识源
```

`carriers/` 下后续使用稳定的保司代码建立子目录，例如 `picc/`、`ping-an/`、`cpic/`。历史失败资料进入知识库前必须移除身份证号、手机号、车牌、VIN、密钥及原始请求报文等敏感信息。

## 入库流程

知识源以 Markdown、JSON、JSONL 维护，入库由 `services/rag/ingest.py` 完成：

1. 读取 front matter 或路径推断 `knowledge_type`、`business_type`、`carrier`、`field_name`、`source`、`version`。
2. 将文档切成目标 300 至 500 token 的语义片段；短 FAQ 或短规则可以低于 300 token，但会在报告中统计。
3. 扫描身份证号、手机号、车牌和 VIN 形态的敏感信息。
4. 使用 `sentence-transformers` 加载 `BAAI/bge-m3` 生成归一化向量。
5. 写入 Milvus collection `insurance_knowledge_chunks`，向量索引使用 HNSW，默认 `M=16`、`efConstruction=200`，在线检索建议 `ef=64`。

可过滤 metadata 字段包括：

```text
knowledge_type, business_type, carrier, field_name, priority, scenario,
related_tool, risk_code, kind_code, normalized_failure_code, effective_from,
source, source_path
```

`generated/` 只保存可再生切片产物，不作为知识源提交。
