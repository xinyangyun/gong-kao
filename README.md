# 2025 重庆市考行测刷题

本地运行的行测练习网页。后端为 Python FastAPI，答题进度保存在 SQLite 中，原卷 PDF 仅从本机提供。

## 运行

```bash
python3 -m pip install -r requirements.txt
python3 -m app
```

打开 `http://127.0.0.1:8000`。

题目由 `data/2025-chongqing-xingce.pdf` 的文字层生成。原卷未附标准答案，可在页面的“答案管理”中导入答案后交卷评分。

## 重新解析 PDF

```bash
python3 -m app.importer
```
