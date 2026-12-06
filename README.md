# PasswordVault — 本地口令保险箱

> A local-only password vault: PBKDF2-HMAC-SHA256 (600,000 iterations) key derivation, AES-256-GCM authenticated encryption, loopback-only web UI. No cloud, no account, your data never leaves your machine.

![tests](https://github.com/seanmercer2007/PasswordVault/actions/workflows/tests.yml/badge.svg)

本地运行的口令与机密信息管理工具。所有数据只保存在本机一个加密文件里，不联网、不注册账号、没有服务器——服务只监听 `127.0.0.1`，浏览器打开即用。

![主界面](docs/screens/04_main.png)

## 功能

- **条目管理**：网站口令、账号、备注的增删改查与关键词搜索，可分类
- **口令生成器**：可调长度与字符集的强口令生成（基于 `secrets` 模块）
- **强度评估**：新建/编辑条目时实时给出主密码与条目口令的强度评级
- **失败锁定**：连续输错主密码触发冷却锁定，抵御在线暴力尝试
- **空闲自动锁定**：默认 5 分钟无操作自动上锁，可在设置中调整
- **加密备份**：可导出/导入加密备份文件，换机或重装后用原主密码即可恢复
- **单文件打包**：可用 PyInstaller 打成单个 `PasswordVault.exe`，双击运行

## 界面一览

|  |  |
|---|---|
| ![口令生成器](docs/screens/12_generator.png) | ![条目详情（口令遮蔽）](docs/screens/13_detail_hidden.png) |
| 口令生成器 | 条目详情（口令默认遮蔽） |
| ![按分类筛选](docs/screens/16_category.png) | ![编辑条目](docs/screens/17_edit.png) |
| 按分类筛选 | 编辑条目 |
| ![设置与安全参数](docs/screens/19_settings_full.png) | ![连续输错后临时锁定](docs/screens/22_lockout.png) |
| 设置与安全参数 | 连续输错后临时锁定 |

更多截图见 [docs/screens](docs/screens)。

## 安全设计

| 威胁 | 对策 |
| --- | --- |
| 加密文件被拷走离线破解 | PBKDF2-HMAC-SHA256，600,000 次迭代派生密钥（实测解锁约 0.15 s，攻击者单核每秒只能试约 7 个口令，见 `docs/benchmark.json`） |
| 数据被篡改 | AES-256-GCM 认证加密：文件头作为 AAD 一并认证，改一个字节都解不开 |
| 恶意网页攻击本地服务 | 仅监听 127.0.0.1 + Host 头校验（防 DNS rebinding）+ 一次性访问令牌，令牌用后即从地址栏清除 |
| 主密码被反复猜测 | 失败计数持久化 + 递增冷却锁定 |
| 内存中明文滞留 | 锁定即释放密钥与明文状态 |

文件格式：`salt | header(JSON, 含迭代次数等参数) | AES-GCM(nonce + 密文 + tag)`，参数全部自描述，换机器拷走文件即可用。

![文件格式](docs/figs/fig_format.png)
![密钥派生](docs/figs/fig_kdf.png)

## 快速开始

需要 Python 3.8+。

```bash
pip install -r requirements.txt
python vault_app.py            # 浏览器自动打开
```

Windows 用户也可以直接双击 `run.bat`（首次自动装依赖）；双击 `build_exe.bat` 可打包单文件 exe。

常用参数：`--data 目录` 指定数据位置（默认 `%APPDATA%\PasswordVault\vault.dat`）、`--idle 分钟` 空闲锁定、`--port 端口`、`--no-browser`。

界面左下角与设置页显示作者信息，编辑 `author.json` 后重启生效。

## 测试

```bash
python -m unittest tests.test_core tests.test_api   # 41 个单元/API 测试
python tests/e2e_shots.py                            # 32 个端到端测试（Playwright，结果见 docs/e2e_results.json）
python tests/benchmark.py                            # KDF 性能与抗暴力破解测量
```

GitHub Actions 会在每次 push 时自动运行单元/API 测试（状态见仓库顶部徽章）；端到端测试需在本地安装 Playwright 后运行。

## 结构

```
vault_core.py   加密核心：密钥派生、保险箱文件格式、条目 CRUD、锁定策略
vault_app.py    本地 HTTP 服务与启动器（仅标准库 http.server）
web/            前端（原生 HTML/CSS/JS，无框架）
tests/          单元、API 与端到端测试
docs/           截图、架构图、测试与性能测量结果
```

![系统结构](docs/figs/fig_arch.png)

## 已知局限与后续计划

- 主密码遗忘无法找回（这是本地加密的固有取舍，不留后门）
- 计划：KDF 升级至 Argon2id（文件头已预留 `kdf` 字段）、条目历史版本、移动端适配

## License

MIT
