# 个人版：历史材料只读绑定

仅供已核验的 Windows 本机启动器使用，默认不绑定。绑定前保留原启动器、运行提交和文件树；
不要重建账本或改写旧路径。部署须另行审批。

在启动器完成代码与解释器核对后、开启 Streamlit 线程前，在原 config() 中以以下步骤替代
逐项读取原始历史路径的循环（ROOT 为私有根，LEDGER 为已核验的续接账本）：

```python
from overnight_quant.data import private_history
archive = private_history.bind(ROOT, original_reference_sha256, LEDGER / "versions")
files = archive.launcher_files()
```

- 摘要来自原独立验收记录，不从现有文件重新生成。仍须校验 history.json、原 BASE、
  目录和价格配置；files 的值为 (路径字符串, 原始字节)。仅 working.json 的物理位置切换到
  保护副本，其内部路径、登记顺序和字节不变。原五股与四股输入及乳业目录仍传逻辑路径。
- 个人确认服务绑定前将原日历参数中的文件位置换成
  `archive.physical(Path(dairy) / "calendar-return.json")`，继续使用独立固定日历摘要。
  不能复制、导入或执行历史环境中的 SDK。旧确认、失败结案、当前代码、旧账本和个人缓存的校验不变。
- evidence/history-references.json 的每个可读路径只对应一份已知长度和摘要。
  archive=true 从 history/<sha256>.bin 读取；sdk-archive-only 仅从原受保护的 A2.1/history
  读取固定 wheel 作为字节证据。未存档的审计记录不开放读取。逻辑路径不查询原卷。
- 只有已绑定的账本 versions 目录中符合原命名的新增索引走原文件重放；清单追加、派发、
  时间预算、授权和独立重放进程均不改。其他未知索引或损坏副本拒绝，不扫描或退回旧工作树。
- 验收：隔离旧路径后重放全部批次、检查历史价格和原披露、取消个人确认、退出重启。
  若核验失败，停止加载并核对独立锚点；只允许恢复同字节副本，不重置登记或重新采集。
