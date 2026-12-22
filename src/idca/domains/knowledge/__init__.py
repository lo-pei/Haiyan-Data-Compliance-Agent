"""知识库领域：账号级云端知识库（旧 `/api/v1/knowledge`）与本地优先工作区（CR-400）。

- `service.py` / `markdown.py` / `rag.py`：旧云端知识库与笔记服务、分块检索、RAG（保留不变）。
- `local_store.py` / `local_frontmatter.py`：本地优先总知识库 / 分知识库的文件系统存储、
  云端镜像与迁移。
- 旧浏览器本地文件夹模式仍由前端 File System Access 实现，仅作一次性导入来源。
"""
