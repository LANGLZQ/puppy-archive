# 更新日志

## v1.0.0
- 小优化（2026-12-23，不升版）：保存视图/智能组、回收站软删除与恢复、收藏★、备注、文档日期/到期日期+到期清单、自定义字段（可搜）、待整理收件箱、相关文档（词频相似度）、文件夹批量导入（子目录转标签）、批量更新、sha256 完整性校验；GUI 收藏/回收站入口与状态栏。旧库自动补字段兼容。
- 首个正式版：文档导入/标签类型/全文搜索/OCR对接/归档规则/导出（无广告）。
- 纯标准库 + tkinter GUI，中文界面，本地优先，无广告无会员无弹窗。
- CLI 演示（demo）、单元测试、PyInstaller 打包与 GitHub Actions 三平台构建。
- 小优化（2026-12-26 11:07轮，不升版仍 v1.0.0）：模糊重复检测 find_duplicates + CLI `duplicates [--ratio 85]`（学 Paperless-ngx document_fuzzy_match）：同哈希分组 + 文本词集 Dice 相似度配对，重扫/OCR 略有差异也能抓；只报告绝不自动删除，无提取文本如实计入 skipped_no_text。测试 22/22/0/0。
- 小优化（2026-12-27，不升版仍 v1.0.0）：归档规则可手动重跑已有文档——核心 `apply_rules_to_existing(rule_index=None, dry_run=True, overwrite=False)` + CLI `rules apply [--index N] [--dry-run] [--yes] [--overwrite]`（学 Paperless-ngx Workflows：新/改规则不自动改已有文档，须手动触发；规则按顺序执行、标签合并）。默认只预览，逐份列出新增标签/类型/对应方变化；类型/对应方保守只填空，已有非空值明示跳过，`--overwrite` 才覆盖并在预览标注；回收站文档跳过并计数，无变化不写盘，非法参数报错。测试 32/32/0/0。
- 小优化（2026-12-26，不升版仍 v1.0.0）：模糊重复检测加样板（boilerplate）降权——有文本文档 >=4 份时，文档频率超过半数的词视为同模板样板词，按 IDF 式权重 w=ln((N+1)/(df+1))+0.1 算加权 Dice（similarity_weighted），配对判定以加权为准，同模板不同金额/编号不再被样板文字误报；每对保留原始 similarity/ratio 并新增 similarity_weighted、shared_boilerplate_tokens，结果明示 boilerplate_applied（有文本 <4 份时为 False 且加权=原始）。CLI `duplicates` 输出原始/加权/共享样板词数。只报告绝不自动删除。测试 25/25/0/0。
