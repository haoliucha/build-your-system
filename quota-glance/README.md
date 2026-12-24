# quota-glance

一眼看清 Claude 订阅额度：**5 小时窗口用了多少、本周用了多少、各自还有多久重置**，以及**当前会话的 context 已经用掉多少**。常驻在 Claude Code 输入框旁边，不用再敲 `/usage`。

![宽窗口：输入框右侧的两行组件](assets/wide.png)

窗口变窄、右侧放不下时，自动收成一行，浮在输入框右上角（同样带颜色、↻ 同样可点）：

![窄窗口：浮在输入框右上角的一行](assets/narrow.png)

> 适用：Claude 桌面版 Code 标签页、终端全屏布局。终端的普通（非全屏）布局没有输入框旁的位置，会退回状态栏文字一行，颜色用 🟢🟡🔴 圆点表示。需要用 **Claude 订阅账号（Pro / Max）** 登录，API key 登录没有订阅额度可显示。

## 怎么读

```
5h   68%  1:43      ↻ 4m
周   92%  2天15小时
ctx  69%  277k/400k
```

| 位置 | 含义 |
|---|---|
| `5h` / `周` | 5 小时滚动窗口 / 7 天窗口 |
| `68%` | 已用百分比，加粗。**颜色就是警报**：绿 `< 70%` · 橙 `70–89%` · 红 `≥ 90%` |
| `1:43` | 5 小时窗口还有 1 小时 43 分重置（精确到分） |
| `2天15小时` | 每周窗口还有 2 天 15 小时重置（精确到小时） |
| `ctx 69%` | 当前会话 context 已用 69%，与官方 Context 面板同一口径，同样按绿 / 橙 / 红上色 |
| `277k/400k` | 已用 277k tokens，自动压缩窗口 400k（窄窗口只显示百分比） |
| `↻ 4m` | 4 分钟后自动刷新；**点一下立即刷新**，刷新中显示 `↻ …` |

三种显示模式按空间自动切换，同一时刻只出现一处：

| 空间 | 显示 |
|---|---|
| 输入框右侧放得下 | 三行对齐（上图为 0.1.0 的两行版本） |
| 右侧放不下 | 一行浮在输入框右上角 |
| 两者都没有（终端非全屏） | 状态栏文字一行，🟢 正常 · 🟡 偏高 · 🔴 快用完 |

### 设计取舍

- **不画进度条。** 进度条和百分比表达的是同一个数，在这么小的位置只会占地方；颜色 + 数字已经同时回答了“多少”和“要不要担心”。
- **列宽固定。** 每列放在定宽格子里，中文字形宽度不一（`周` 不等于两个英文字符宽）也不会错位，两行的百分比永远对齐在 `%` 上。
- **倒计时而不是“上次更新于 14:32”。** 倒计时会动，一眼就知道数据是活的；时间戳还得心算差值。

## 数据怎么更新

| 方式 | 时机 | 说明 |
|---|---|---|
| 被动 | 每轮对话结束 | Anthropic 每次回复都在响应头里带上当前额度，引擎读到后推给插件 |
| 周期 | 每 5 分钟 | 主动查询用量接口，不说话时也能看到别的会话 / claude.ai 网页消耗的额度 |
| 手动 | 点 `↻`，或运行 `/usage-refresh` | 立即查询一次 |

任何一种拿到新数据，自动刷新倒计时都会重新从 5 分钟开始。

`ctx` 那一行是本会话自己的数据，由 Claude Code 在本地估算，读取不发任何请求：每轮对话结束自动更新，每 5 分钟自动刷新或点 `↻` 时也会重读一次。**分母是自动压缩窗口**（官方面板里的 “Auto-compact at”，如 400k），不是模型的最大窗口（如 1M）；改了这个设置后，下次刷新就按新值算。不同会话各显示各的。

主动查询用的是 `/usage` 命令背后的同一个用量接口（`api.anthropic.com/api/oauth/usage`），**不消耗额度**。插件通过 `$.session.authorize()` 拿到的只是一个不透明句柄，凭证由 Claude Code 在请求时自己填进请求头、且只发往 Anthropic 自己的域名——插件看不到也带不走你的凭证。这个接口没有公开文档，将来变动时插件会自动退回到被动更新，不会报错。

## 安装

在 Claude Code 终端里：

```text
/plugin marketplace add haoliucha/build-your-system
/plugin install quota-glance@build-your-system
```

或在 shell 里：

```bash
claude plugin marketplace add haoliucha/build-your-system
claude plugin install quota-glance@build-your-system
```

桌面版里 `/plugin` 不可用时：点输入框旁的 **+** → **Plugins** → **Add marketplace** 填 `haoliucha/build-your-system` → **Add plugin** 选 `quota-glance`。

装好后新开一个会话即生效。

## 命令

| 命令 | 作用 |
|---|---|
| `/usage-refresh` | 立即刷新额度，并在对话里回显一行当前读数 |

## 目录

```text
quota-glance/
├── .claude-plugin/plugin.json
├── hooks/
│   ├── hooks.json        # 声明 hooks 模块
│   ├── register.tsx      # 数据拉取、三种显示模式、命令
│   └── refresh.tsx       # 可点击的 ↻ 图标（surface module）
├── types/index.d.ts      # 插件状态的类型契约
├── tests/                # claude plugin test
└── assets/               # README 配图
```

## 开发

```bash
claude plugin validate quota-glance
claude plugin test quota-glance
```

本地试跑：`claude --plugin-dir "$(pwd)/quota-glance"`。

## License

MIT
