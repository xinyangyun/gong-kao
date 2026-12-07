# 2025 重庆市考行测刷题

本地运行的行测练习网页。后端为 Python FastAPI，答题进度保存在 SQLite 中，题目和答案解析分别从两份 PDF 自动提取。

## 运行

```bash
python3 -m pip install -r requirements.txt
python3 -m app
```

打开 `http://127.0.0.1:8000`。

题目由 `data/2025-chongqing-xingce.pdf` 的文字层生成。页面右上角的“原卷对比”会在新标签页打开原卷。正确答案和逐题解析由 `data/2025-chongqing-xingce-answers.pdf` 提取，点击“查看答案解析”按题查看，交卷时直接使用内置标准答案评分。

## 重新解析 PDF

```bash
python3 -m app.importer
python3 -m app.explanations
```
