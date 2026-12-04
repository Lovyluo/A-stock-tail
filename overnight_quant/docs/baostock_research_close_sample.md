# 五股日线取证：操作说明与待批单

仅为历史样本研究取证，不是候选评分、推荐或交易判断。冻结池 SHA-256
`b902b5cf0d7bc1fc2703e5d80f6863348ab26e58b19e58eb6cb6b9d04627f9b1`。研究池按样本出现日期数、同分时来源组合字典序截取；五股全部保留。未取得任何新增日线或日历。

## 身份依据

下表的匹配仅指官方披露支持该代码、交易所及来源名称；“最新核对”指本次引用的最新静态披露，不代表实时名称或交易状态。历史全量别名及名称生效细节未核验，不据此解释 THS 市场枚举。

| THS原值／来源记录 | 对应身份 | 历史及最新核对依据 |
|---|---|---|
| 17／600280 中央商场 | 上交所 `sh.600280` | [11-27 公告](https://big5.sse.com.cn/site/cht/www.sse.com.cn/disclosure/listedinfo/announcement/c/new/2026-11-27/600280_20261127_4LJH.pdf#page=1)支持名称及代码，披露 11-24 至 11-26 异常波动。 |
| 17／603030 全筑股份 | 上交所 `sh.603030` | [11-20 公告](https://big5.sse.com.cn/site/cht/www.sse.com.cn/disclosure/listedinfo/announcement/c/new/2026-11-20/603030_20261120_5NAS.pdf#page=1)及[交易所披露记录](https://www.sse.com.cn/regulation/supervision/dynamic/c/10839228/files/49ab23856eb44f71a60909f80dba1b78.pdf#page=27)支持代码与简称；未逐日验证该时段简称。 |
| 17／603960 克来机电 | 上交所 `sh.603960` | [11-27 公告](https://big5.sse.com.cn/site/cht/www.sse.com.cn/disclosure/listedinfo/announcement/c/new/2026-11-27/603960_20261127_5M26.pdf#page=1)。公告时公司表示暂无人形机器人相关产品；THS 原文并非产品或经营事实。 |
| 22／600180 `*ST瑞茂` | 上交所 `sh.600180` | [4-29 交易所记录](https://big5.sse.com.cn/site/cht/www.sse.com.cn/disclosure/magin/announcement/ssereport/c/c_20260429_10817106.shtml)的历史简称为“瑞茂通”；[11-27](https://big5.sse.com.cn/site/cht/www.sse.com.cn/disclosure/listedinfo/announcement/c/new/2026-11-27/600180_20261127_BP4A.pdf)和[11-30 风险提示](https://big5.sse.com.cn/site/cht/www.sse.com.cn/disclosure/listedinfo/announcement/c/new/2026-11-30/600180_20261130_1QI0.pdf#page=1)使用带风险标记的简称，记载自 4-30 起实施风险警示及可能终止上市。只采信公告所述日期和范围；“面值退市博弈”保留为 THS 归因，不是已证实结局。 |
| 33／002144 宏达高科 | 深交所 `sz.002144` | [08-24 半年报](https://static.cninfo.com.cn/finalpage/2026-08-24/1225490307.PDF#page=6)及[11-27 公告](https://static.cninfo.com.cn/finalpage/2026-11-27/1225690621.PDF#page=1)支持交易所、代码和简称；后者披露 11-24 至 11-26 异常波动。 |

五股静态匹配均有依据，风险、停复牌、可交易性仍待核实。后如遇身份冲突、日期缺失、状态或证券返回不兼容，不缩池、不换股。

## 操作说明

从获审工作树根目录运行，`$python` 使用现有解释器，默认只描述合同（不导入 BaoStock）：

```powershell
& $python -B -m overnight_quant.data.baostock_close_sample
& $python -B -m overnight_quant.data.baostock_close_sample validate --plan $plan --plan-sha $planSha
& $python -B -m overnight_quant.data.baostock_close_sample verify --output $output --confirmation-sha $trustedConfirmationSha
```

计划以描述输出的合同行为为准，去掉输出状态 `status` 和 `logical_calls`，加上 `run_date`（ISO 日期）、北京时间 `window_start/window_end`、获审 `approved_sha`、仓外全新绝对 `output`、`scope`、`sdk_wheel` 和五股 `identity_status`。静态核对支持的每股为 `SUPPORTED_STATIC`；其他状态拒绝。用独立保存的计划、确认 SHA-256 核对，不能重算被改文件替代锚点。无确认或清理不明一律不视为成功。

文件操作仅支持 Windows 直接映射到本地固定卷的绝对盘符路径。入口先检查盘符和各级目录项属性，不解析链接目标。UNC、映射网络盘、替代盘符、相对路径、设备路径、特殊路径组件、重解析点以及无法确认的路径一律拒绝；输出仅允许最后一级尚未创建，仍须在仓库外。默认描述无需输入路径。使用不会被其他进程并发改链或重映射的受控目录；逐级检查不提供对并发路径替换的原子保护。

隔离测试使用 `scope=TEST_ONLY`、`sdk_wheel=null`，用 `fixture --plan ... --plan-sha ... --fixture ...` 和专项测试临时材料。真实执行只接受 `LIMITED_LIVE`、隔离环境的已核验 0.9.4 wheel 及相符的安装文件。执行入口为 `execute --plan $plan --plan-sha $planSha --approval $approval --approval-sha $approvalSha`；当前没有许可。用于本次研究的批准绑定完整计划 SHA、固定代码、实际用户原文及人工核对；复用既有本地引用完整性检查，不创建默认可执行示例。哈希不是认证或上游授权。

## DRAFT_NOT_AUTHORIZED（用户另批）

- 待填：获审代码 SHA、执行日期 R、北京时间同日起止窗口、仓外全新输出及独立批准锚点。用途仅个人内部历史收盘取证、不公开传播；用途依据 UNKNOWN，须明确知情，不得将其当上游授权或忽略已知禁止。
- 同批次日历查询一次，范围 R-120 至 R-1（自然日）。取严格早于 R 的最近 21 个交易日，D 为共同最后一日；向五股分别取这一区间的日线 `date,code,close,adjustflag,tradestatus`，频率 `d`，`adjustflag=2`。不因某股缺失而改变 D 或日期序列。只留收盘端点，不计算收益，前复权价不与腾讯未复权价拼接。
- 上限：登录 1、日历 1、五股日线各 1、已登录且仍在边界内时登出 1，共最多 8 次 SDK 逻辑调用。单独记录钩子观察到的 SDK 消息、TCP 连接尝试；它们不证明服务端收到，底层包数 UNKNOWN。0.9.4 的 `ResultData.next()` 可能发续页消息；入口仅读首响应 `fields/data`，不调用迭代器。在额外消息或重连发生前拦截，不重试。
- 工作时钟从入口模块开始，含前置检查、worker 启动、SDK、逐次封存及退出，115 秒；现有进程回收最多共享 5 秒，实际检查含批次报告落盘须在入口起点后严格小于 120 秒。解释器在模块前的启动、确认持久化不计入这 120 秒；未实网验收。截止或窗口外不发新请求，失败不补采，保留原件和部分记录。清理不明、无可靠派发回执时不假设零次或重新启动。
- `*-return.json` 保存 SDK 原样字段和字符串行，不是网络原始响应。保留来源状态原值，停牌及填充语义 UNKNOWN。目录独占创建，不覆盖、不删除。保存失败、非正/非有限收盘、重复或缺日期、身份/复权不符及执行状态不明均拒绝完整通过；独立重放检查锚点、流程、日历和全部五份序列。

旧 11/02 五股材料使用旧合同独立读取，不作为这五股的日线证据。三份 THS 材料均事后取得，不作当时可见或无前视回测依据。正式资格、readiness、生产绑定及交易输出不变。
