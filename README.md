# 小狗文档归档 puppy-archive v1.0.0

本地文档归档库：导入、标签/类型/对应方、全文搜索、OCR 对接、归档规则、导出。
无广告、无会员、无弹窗，纯标准库 + tkinter，数据默认 `~/.puppy-archive`（`--data-dir` 可改）。

## 功能
- **导入**：复制原件入归档库，sha256 哈希去重（重复导入明确提示、不重复存）。
- **文本提取**：txt/md/csv/log/json 直接读；PDF 用标准库粗提取（解 FlateDecode 流里的文本），
  提取不到会诚实标注「可能需 OCR/外部工具」；图片走 OCR。
- **OCR 对接本地 tesseract**：自动检测 `tesseract` 命令，有则真调用识别（中文+英文），
  **没装就诚实提示未安装并跳过，绝不假装识别**。安装：Windows 用 UB-Mannheim 版，macOS `brew install tesseract tesseract-lang`，Linux `apt install tesseract-ocr tesseract-ocr-chi-sim`。
- **元数据**：标签/文档类型/对应方增删改与筛选（仿 Paperless-ngx 四元数据中的三项+标题）。
- **全文搜索**：倒排索引+打分排序，中文 bigram 分词，标题/标签命中权重更高，带摘要片段。
- **归档规则**：文件名/内容含关键词 → 自动打标签/设类型/设对应方，导入时自动应用；改/新增规则后可用 `rules apply` 手动重跑到已有文档（默认只预览逐份列变化，`--yes` 才写入，可 `--index N` 只跑单条；标签合并，类型/对应方默认保守只填空不覆盖已有值，`--overwrite` 才覆盖并在预览标注；回收站跳过并计数，无变化不写盘）。
- **导出**：按标签/类型/全部导出 zip（原件+metadata.json，含收藏/备注/日期/自定义字段），文件名防穿越清洗。统计总览。
- **保存视图/智能组**：把搜索词+标签/类型/对应方/仅收藏存成命名视图，随时一键跑（同名覆盖）。
- **回收站**：删除先软删除可恢复，彻底删除需 `--yes`；回收站文档不进搜索/导出/统计。
- **收藏★/备注/日期/自定义字段**：文档日期与到期日期分离，`expiring` 列到期清单；备注与自定义字段（如金额=3000）可全文搜。
- **待整理收件箱**：无标签无类型的文档一键列出；**相关文档**按词频相似度推荐（非 AI）。
- **文件夹批量导入**：递归导入、子文件夹名自动转标签、重复跳过并汇总失败；**批量更新**多份加/去标签等（先全校验）。
- **完整性校验**：`verify` 逐份核 sha256，检出原件缺失/被篡改。
- **模糊重复检测**：`duplicates [--ratio 85]` 同哈希分组 + 文本词集 Dice 配对，只报告绝不自动删除；有文本文档 >=4 份时启用样板降权（df 超过半数的同模板词按 IDF 式权重降权，判定以加权相似度 similarity_weighted 为准，原始 similarity 与共享样板词数一并输出），同格式发票等同模板不同金额/编号不再被样板文字误报；有文本 <4 份时明示未降权（加权=原始）。

## 用法
```bash
python puppy_archive.py                                  # GUI
python puppy_archive.py --cli demo                       # 临时目录端到端演示
python puppy_archive.py --cli import 合同.pdf --tags 合同,2026 --type 合同 --correspondent 某公司
python puppy_archive.py --cli search 发票 --tag 财务
python puppy_archive.py --cli rules add --keyword 发票 --tags 财务 --type 发票
python puppy_archive.py --cli rules apply                  # 预览规则对已有文档的变化（默认不写入）
python puppy_archive.py --cli rules apply --yes            # 确认写入；--index 0 只跑单条，--overwrite 覆盖已有类型/对应方
python puppy_archive.py --cli export 备份.zip --tag 财务
python puppy_archive.py --cli ocr-status
python puppy_archive.py --cli import-dir ~/待归档          # 批量导入，子目录转标签
python puppy_archive.py --cli views add 财务发票 --query 发票 --tag 财务
python puppy_archive.py --cli views run 财务发票
python puppy_archive.py --cli update <id> --favorite --expiry 2027-01-15 --custom 金额=3000 --notes 押金已付
python puppy_archive.py --cli expiring --days 30          # 到期清单
python puppy_archive.py --cli untriaged                   # 待整理收件箱
python puppy_archive.py --cli related <id>                # 相关文档
python puppy_archive.py --cli trash <id>                  # 移入回收站；restore 恢复；purge --yes 彻底删
python puppy_archive.py --cli verify                      # 完整性校验
python puppy_archive.py --cli duplicates --ratio 85       # 模糊重复（样板降权，只报告不删除）
python puppy_archive.py --cli stats
```
打包 `python build.py`；测试 `python -m unittest discover -s tests -v`。

## 诚实短板
没有 ML 自动分类、邮件导入、多用户权限、PDF/A 转换；PDF 文本只是粗提取，扫描件 PDF 需先转图片再 OCR（见 RESEARCH.md）。
