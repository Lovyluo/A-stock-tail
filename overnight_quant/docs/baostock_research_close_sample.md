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

## 量子科技原文标签下的有限同组研究（v2）

这是对两份历史 THS 样本的研究分组，不是完整概念成分池、热点排名或推荐。两份各不少于 2 个精确来源组合，且并集不超过 5 个的标签共有 6 个；该标签因两份重复出现的组合最多而入选。完整并集按冻结顺序为 `sh.603038`、`sz.000521`、`sz.000555`、`sz.002076`，没有第五只。研究池及静态身份、原文行证据保存在仓外，SHA-256 为 `ea9741b976e3431afb3e4fe478ba9b76f10bd99b69b9fca0f09c80a4f359cd67`。静态身份不认证 THS 市场枚举，也不代表实时风险或可交易性。

```powershell
# 从经审核的代码工作树运行；默认 describe 仍是旧五股 v1。
& $python -B -m overnight_quant.data.baostock_close_sample describe --contract baostock_research_quantum_close_sample_v2
# 下列命令须等固定代码、计划和相应独立锚点就绪。validate 与 verify 不请求行情。
& $python -B -m overnight_quant.data.baostock_close_sample validate --plan $plan --plan-sha $planSha
& $python -B -m overnight_quant.data.baostock_close_sample verify --output $output --confirmation-sha $trustedConfirmationSha
```

执行时按带 SHA 锚点的计划选择合同，不能通过 `--contract` 覆盖计划。v2 真实执行仍需与该版本、该计划精确匹配的独立新许可；旧 v1 许可不兼容。本轮计划是不可执行草案，无日期窗口或真实批准。v1 旧计划与材料保持原样，并继续按 v1 独立核验。

沿用 BaoStock 0.9.4 及同一已验收隔离环境，日历 1 次确定严格早于运行日期 R 的共同 D 及 21 个端点，四股各 1 次前复权（`adjustflag=2`）日线，保留 SDK 返回字段与原状态。最多 7 次 SDK 逻辑调用、7 次可观测 SDK 消息、1 次连接尝试（含登录、边界内必要登出），不推断底层网络包数。115 秒工作加共享清理最多 5 秒；报告完成后的实际检查严格小于 120 秒，解释器入模块前启动及最终确认持久化另计。路径、失败停止、封存与回收规则照旧；缺日、身份或复权不符不得缩池、换股或移动 D。

取得真实整批后，才按原公式比较 C5/C10/C20、样本内最大收盘回撤及 D 相对样本最高收盘；不用作实际价格、收益、行业或市场超额、龙头或买卖判断。两份题材的实际取得时间独立保留，不作当时已知或实时依据。

## 乳业三股 v3：独立历史窗口

仅描述，不启动 SDK。默认仍为五股 v1，四股 v2 和原重放方式不变。

```powershell
& $python -B -m overnight_quant.data.baostock_close_sample describe --contract baostock_research_dairy_close_sample_v3
```

固定来源三元组和顺序：`(17,600127,金健米业)` → `sh.600127`、`(17,605179,一鸣食品)` → `sh.605179`、`(33,300313,天山生物)` → `sz.300313`。代码为六位字符串，市场原值为整数。逐股静态身份核对不证明市场枚举、业务归属、风险或可交易性。

计划沿用上述公共字段，另须提供 `evidence_dirs`，键严格为 `a1`、`a2`、`a3`，值为受控固定卷上的证据目录绝对路径。保留原始目录布局、引用的历史批次路径和归档 wheel，不使用链接或并发改写。下列 SHA-256 固定在合同内，不能以本地重算值替换：

| 目录及主文件 | SHA-256 | 复核内容 |
|---|---|---|
| a1/research-universe.json | `b2d3a27e4508044d75aa2982df3c40abb63fdf8fb6e9652575c6894523411e3c` | 冻结顺序、筛选附件及前两份归因 |
| a2/comparison.json | `2de9e06ed758c7e5eb0d3c0c060871d5b2a8aab90a10acd1f726feb0e60025ad` | 回指 A1，三批归因、回执、封存文件和成员贯穿 |
| a3/identity.json | `ddf8bea8e4c572d716c56d5cdf1b91119d77f5841bc5af3382e4d31f0f6fece9` | 回指 A1/A2，证据索引、披露文件、检索回执、主体和适用期间 |

`evidence_sha` 和 `evidence_tree` 标记历史证据基线；`authorized_for_capture=false` 必须保留。真实执行另需新版本 `approved_sha`、实际北京时间执行日 R、同日半开窗口、仓外未占用输出、独立计划哈希和绑定该计划与版本的单次用户许可。不得使用旧许可。沿用 `validate`、`verify` 命令；v3 校验、worker 和重放都重新核对证据字节，真实批次重放也须保留归档 wheel。重放不登录、不查询。

R 必须严格晚于 D（2026-12-14）。日历仅查 2026-08-17 至 D，含首尾、逐日升序共 120 行，标记仅 `0`/`1`。D 必须标 1，最后 21 个标 1 日期的末三项必须依次为 12-10、12-11、12-14；不预填首日，不移动 D。身份覆盖整个日历范围。三股逐行匹配同一有序序列，`frequency=d`、`adjustflag=2`、`date,code,close,adjustflag,tradestatus`；收盘须有限且为正。状态原值保留，语义 UNKNOWN，不剔除 0、不补值。

沿用 0.9.4 安装及文件核验。登录、日历、逐股日线、必要登出共最多 6 次逻辑调用、6 条可观察消息、1 次连接尝试，底层包数未知。115 秒工作、最多 5 秒共享清理，完成检查严格早于总截止，模块前启动和最终确认持久化另计。封存 SDK 原样返回后再判定；缺证、错序、额外派发、超时、清理不明或确认异常均不能通过，不重试、不缩组。TEST_ONLY 合成验证不代表实网预算或真实端点已验证。

## 六股独立合同 v4（WP4-B2-B，DRAFT_NOT_AUTHORIZED）

只读描述：`python -B -m overnight_quant.data.baostock_close_sample describe --contract baostock_research_six_close_sample_v4`。
结果为 NOT_AUTHORIZED、零调用。默认合同仍为 v1。v4 只新增取证入口的合同分支，不登记价格、不改变原历史读者或个人版。

| 组 | 依次派发的规范身份 | 末两份来源关系 |
|---|---|---|
| 机器人 | sh.603169 兰石重装、sz.002645 华宏科技、sz.003036 泰坦股份、sz.301053 远信工业 | 新增、延续、新增、新增 |
| 量子科技 | sh.600120 浙江东方、sz.000555 神州信息 | 延续、新增 |

**证据准入。** 计划按描述中的固定字段，加通用执行字段、六股 `identity_status` 和仅含以下三键的 `evidence_dirs`。目录都须是直接本地固定卷上的受控绝对路径，使用原文件，不在仓库中附带私人材料。

| 目录键 | 必需文件 | 核对 |
|---|---|---|
| pool | pools.json | 冻结日期、账本、三批索引锚点、两组原始三元组 |
| a0 | six-source-check.json | 12-16、25、28 的批次、行号（从 0 起）、精确标签、来源 ID 及关系 |
| a1 | identity.json、身份核对与证据表.md、WP4-B2-B.md、index.csv | 静态身份、适用期、历史版本与相互引用；按索引核对 official、receipts、panels 内的公告、目录、回执与交易所表 |

固定 SHA-256 见 `SIX_CONTRACT`。计划、worker 和独立重放均须通过同一证据核对。A0 的候选不构成规范身份，A1 的静态核对不构成取价许可。保留历史证据基线 `55683d9b977627842c720f3ffc1c59d17931c573`；执行版本必须另批，禁止继承旧计划或许可。

**日期和数据。** 实际北京时间 R > D = 2026-12-28。日历仅查 2026-08-31 至 D，120 个自然日唯一、升序、逐日完整，标记仅字符串 0 或 1。取截至 D 的最后 21 个标 1 日期；必须包含 12-25 及 D，不预设首端点或两日相邻。每股身份须覆盖整个日历区间。日线 `d`、前复权 `2`，字段 `date,code,close,adjustflag,tradestatus`，六股各 21 行，日期及次序完全相同。逐响应先封存 SDK 返回原值，再验证；原状态含 0 或空串均保留，语义 UNKNOWN。不得用其他窗口的同代码价格补足 126 行。

**上限与停止。** 0.9.4 的 wheel 和已安装源码沿用原校验。登录 1、日历 1、六股各 1、必要登出 1：最多 9 次逻辑调用、9 条可观察消息、1 次连接尝试，网络包数未知。工作 115 秒，清理共享最多 5 秒，确认检查严格早于 120 秒；模块前启动及最终确认持久化另计。不翻页、重试、重连、换源、换股或缩组。每份返回信封绑定同一 intent 摘要。异常、超时、清理不明、文件损坏或确认缺失均停止，不发布部分结果。保存独立确认锚点后用上述 verify 入口禁网重放，核对报告、逐阶段派发、进程回收及全部端点。

**研究边界。** 仅在同一真实批次完整通过后，才可按冻结的两组分别切出 12-25 与 12-28，以同一批次标识交给 `theme_price_strength.observe`。不混排；两人组只作小样本描述。一个区间不能生成三份核心观察命中。TEST_ONLY 隔离演练不证明真实日历、价格、网络预算或可交易性。

**仅 v4 的收盘原值格式。** 取证和独立重放对所有 126 个端点（含非比较日）逐项完整匹配 `[0-9]+(?:\.[0-9]+)?`，再验证有限且严格大于零。保留原字符串，不去空格、不改写或转浮点。异常即拒绝整批，停止后续证券派发，保留必要登出及清理。v1 至 v3 沿用原判据。

**另批项。** 获审执行 SHA、R、北京时间同日半开窗口、归档 wheel 及三目录、未占用的仓外输出、计划摘要、个人内部用途及 UNKNOWN 知情确认、无已知禁止与独立单次授权原文及锚点。未提供这些材料不得执行。
