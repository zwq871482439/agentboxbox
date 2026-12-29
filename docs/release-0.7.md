# 0.7 更新说明

0.7 只做一件事：**自己天天用着可靠、好配。**

## 盒子重开、电脑重启，不用再碰 Cursor

- 装进 Cursor、Claude Code、Codex 的接法换了：编程软件起一个很小的转发程序（放在 `%LOCALAPPDATA%\agentboxbox\bin`，不随版本变），不再直接连网址。盒子退出再开、电脑重启后先开了编程软件，下一次派活照常能用。
- 盒子没开时派活，回话是「猫猫盒子没开：打开后再说一遍，不用重启编程软件」。
- 升级盒子不用重装进编程软件，编程软件也不会占着 exe。
- 0.6 用旧接法装的：「帮手」页编程助手工牌「⋯」→「怎么派活」里有一行提示，重装一次就好。

## 帮手别添乱

- **拦危险命令**：帮手在工作目录以外大范围搜索（`grep -r`、`rg`、`find`、`dir /s`、`Get-ChildItem -Recurse` 指到盘符根、用户目录）、用 `-ExecutionPolicy Bypass` / `-EncodedCommand` 起 PowerShell、改 git 配置，盒子在命令真跑之前拦下，告诉它怎么改；包在 `cmd /c`、`bash -c`、`pwsh -Command` 里的也拦。被拦的命令列在交付单里。
- **不许自己 push、开 PR**：卡上写了 `"allow": ["push"]` / `["pr"]` 才放行。
- **叫停卡住的命令**：编程助手多了一个 `stop_command`，只停那一条命令，帮手接着干；这一轮里帮手不会再跑同一条。
- **不改 git 身份**：帮手提交时署名「帮手名 (猫猫盒子)」，不再往你的仓库配置里写名字；仓库配置被改了，交付单里提醒。
- **留言不串**：留言跟着任务走，任务结束后才到的不会进下一个任务；给编程助手留言，回执说清有没有人会看到。

## 好配

- **账号和帮手分开管**：顶栏多了「账号」。一个账号 = 一个模型平台 + 一把 key，在账号页加、换 key、看额度、看谁在用；好几个帮手可以用同一个账号。加帮手只挑账号和模型，不再填 key 和地址。还有帮手在用的账号删不掉。升级时按「接口地址 + key」自动合成账号，不用重填。
- **停用的帮手不占工位**：帮手可以配很多个，同时上岗最多 6 个。工牌「⋯」里「下岗 / 上岗」；在干活的问「做完再下」还是「现在停」。
- **一个项目一个编程助手**：编程助手绑一个项目（第一次派活时自动绑，或者「＋ 加一个编程助手」时选项目文件夹）。帮手页点编程助手的工牌，能看、能改这个项目的规矩和测试命令；派进这个项目的任务自动带上规矩。第二个起的编程助手装在自己的项目里；办公室里几个编程助手并排坐，桌下写着管哪个项目。
- **登记测试命令**：项目登记了测试命令（帮手页或编程助手用 `project` 工具，盒子会先猜一个），代码任务交回时盒子在后台跑一遍，不过就自动退回给帮手，不到编程助手那儿。同一时间只跑一个。
- **每个代码任务一份副本**：编程助手不用再自己开 worktree。盒子给每个代码任务开一份副本（分支 `bx/<任务号>`），交回时告诉你分支，合不合你定；任务完了收掉，有没提交的改动就留着，任务详情里能点「删掉副本」。

## 界面少了一半

- 顶栏只剩 任务 / 帮手 / 账号 / 设置；「工作中」「成功率」拿掉了，自检只在有问题时出来。「能力」并进设置。
- 帮手页：编程助手一段、帮手一段、没上岗一段；点工牌开一个抽屉，看在干什么、改账号和模型都在里面。编号、「A 位」、页脚这些不帮你做决定的都去掉了。
- 任务页：表格只留标题、项目、帮手、状态、更新；能按项目筛；没填单价时不再显示假的「约 ¥0.00」。
- 设置：调参项只留「单条命令上限」「记录保留」两个，其余还在 settings.json 里。
- 「怎么派活」：一个「装进 Cursor」按钮 + 一句用法，贴话收起来。

## 少一些冤枉和看不懂

- 共用工作副本时「有提交」检查只看这个任务自己的文件，退回原因列出文件名。
- 只撞在目录上的不再提醒撞车，撞到同一个文件才提醒。
- 卡上有不认识的字段（比如 `description`）直接报错，不派出去。
- 「最近的动作」去掉帮手命令开头多余的「cd 工作目录 &&」。
- 在干活的帮手不再被当成「刚招、还没开箱」藏起来；办公室动画卡住时状态跟上。

## 升级

- 从托盘退出 0.6，把新 exe 放进原来那个文件夹，双击。`data\` 沿用；key 自动合成账号，旧的那份留着。
- 想以后盒子重开不用重启 Cursor：「帮手」页编程助手工牌「⋯」→「怎么派活」，重装一次。

## 已知问题

- 编程软件里的对话闲着时叫不醒：帮手交回以后，要你在对话里说一句它才会去确认。桌面通知会提醒你。
- 目前只有 Windows 版。

---

## In English (short)

0.7 is about everyday reliability. Coding apps now start a tiny relay instead of connecting to a URL, so restarting the box
or the PC no longer means restarting Cursor. The box blocks risky helper commands before they run (wide searches outside the
working folder, PowerShell bypass flags, git config changes, push / PR unless the card allows it), and the coding assistant
can stop a stuck command. Model-platform accounts are separate from helpers: one key, many helpers; off-duty helpers don't
take a slot. Each coding assistant looks after one project, with project rules added to every task there. Each code task
gets its own copy of the repository (branch `bx/<task>`), and a registered test command runs when the task comes back:
if it fails, the task goes back to the helper automatically.
