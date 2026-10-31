# iOS MCP 闲鱼币自动化 - 完整交接文档

> 创建日期：2026-10-08
> 最后更新：2026-10-08
> 作者：Qoder AI Agent
> 适用对象：接手此项目的开发者/用户

---

## 目录

1. [项目概述](#一项目概述)
2. [环境配置](#二环境配置)
3. [iOS MCP 使用指南](#三ios-mcp-使用指南)
4. [闲鱼币任务完整流程](#四闲鱼币任务完整流程)
5. [聊天记录关键节点总结](#五聊天记录关键节点总结)
6. [踩坑记录与经验教训](#六踩坑记录与经验教训)
7. [文件清单](#七文件清单)
8. [后续优化方向](#八后续优化方向)

---

## 一、项目概述

### 1.1 项目目标
使用 iOS MCP（Model Context Protocol）远程操控越狱 iPhone，自动化完成闲鱼 APP 的"闲鱼币"每日任务，**不注入任何插件**，纯模拟真人触控操作。

### 1.2 设备信息
| 项目 | 值 |
|------|-----|
| 设备型号 | iPhone 13 mini (iPhone14,4) |
| iOS 版本 | 17.3.1 |
| 越狱方式 | roothide |
| 屏幕分辨率 | 375×812 @3x |
| IP 地址 | 192.168.1.141 |
| MCP HTTP 端口 | 8090 |
| MCP 地址 | http://192.168.1.141:8090/mcp |
| 闲鱼 Bundle ID | com.taobao.fleamarket |

### 1.3 项目来源
- iOS MCP 项目地址：https://github.com/witchan/ios-mcp
- 需要在越狱 iPhone 上安装并运行 MCP 服务器

---

## 二、环境配置

### 2.1 前置条件
1. **越狱 iPhone**：需要 roothide 或其他兼容越狱
2. **iOS MCP 服务器**：已安装在手机上，HTTP 端口 8090
3. **同一局域网**：电脑和手机需要在同一 WiFi 网络下
4. **闲鱼 APP**：已安装并登录

### 2.2 验证连接
```bash
# 测试 MCP 连接
curl -s -X POST http://192.168.1.141:8090/mcp \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'

# 获取设备信息
curl -s -X POST http://192.168.1.141:8090/mcp \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"get_device_info","arguments":{}}}'
```

### 2.3 MCP 可用工具（46个）

| 分类 | 工具 | 说明 |
|------|------|------|
| **触控手势** | tap_screen, swipe_screen, long_press, double_tap, drag_and_drop | 精确坐标操作 |
| **硬件按键** | press_home, press_power, press_volume_up/down, toggle_mute, wake_and_home | HID 模拟 |
| **文字输入** | input_text, type_text, press_key | 剪贴板或 HID 输入 |
| **截图** | screenshot, get_screen_info | Base64 JPEG 截图 |
| **APP管理** | launch_app, kill_app, list_apps, list_running_apps, get_frontmost_app, get_app_info, install_app, uninstall_app | APP 生命周期 |
| **无障碍/UI** | get_ui_elements, get_element_at_point, tap_element, wait_for_element, wait_for_disappear, ocr_screen, describe_screen | UI 元素操作 |
| **剪贴板** | get_clipboard, set_clipboard | 读写剪贴板 |
| **文件系统** | list_dir, read_file, write_file | 读写文件 |
| **日志** | get_syslog, get_crash_logs, read_crash_log | 系统日志 |
| **设备控制** | get_brightness, set_brightness, get_volume, set_volume | 亮度音量 |
| **URL Scheme** | open_url | 打开 URL |
| **Shell** | run_command | 完整 root 权限 |

---

## 三、iOS MCP 使用指南

### 3.1 通信协议
- **协议**：JSON-RPC 2.0
- **方法**：POST 请求
- **Content-Type**：application/json

### 3.2 核心命令模板

```bash
# 通用模板
curl -s -X POST http://192.168.1.141:8090/mcp \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":N,"method":"tools/call","params":{"name":"TOOL_NAME","arguments":{PARAMS}}}'
```

### 3.3 常用命令速查

```bash
# 1. 截图（返回 base64 图片）
curl -s -X POST http://192.168.1.141:8090/mcp \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"screenshot","arguments":{}}}'

# 2. 点击坐标
curl -s -X POST http://192.168.1.141:8090/mcp \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"tap_screen","arguments":{"x":187,"y":496}}}'

# 3. 滑动（从A点到B点）
curl -s -X POST http://192.168.1.141:8090/mcp \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"swipe_screen","arguments":{"fromX":187,"fromY":600,"toX":187,"toY":200,"duration":500}}}'

# 4. OCR 文字识别
curl -s -X POST http://192.168.1.141:8090/mcp \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"ocr_screen","arguments":{"languages":["zh","en"]}}}'

# 5. 按 Home 键
curl -s -X POST http://192.168.1.141:8090/mcp \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":5,"method":"tools/call","params":{"name":"press_home","arguments":{}}}'

# 6. 杀进程
curl -s -X POST http://192.168.1.141:8090/mcp \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":6,"method":"tools/call","params":{"name":"kill_app","arguments":{"bundle_id":"com.taobao.fleamarket"}}}'

# 7. 启动 APP
curl -s -X POST http://192.168.1.141:8090/mcp \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":7,"method":"tools/call","params":{"name":"launch_app","arguments":{"bundle_id":"com.taobao.fleamarket"}}}'

# 8. 获取 UI 元素（无障碍树）
curl -s -X POST http://192.168.1.141:8090/mcp \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":8,"method":"tools/call","params":{"name":"get_ui_elements","arguments":{}}}'

# 9. 长按
curl -s -X POST http://192.168.1.141:8090/mcp \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":9,"method":"tools/call","params":{"name":"long_press","arguments":{"x":187,"y":496,"duration":1000}}}'

# 10. 输入文字
curl -s -X POST http://192.168.1.141:8090/mcp \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":10,"method":"tools/call","params":{"name":"input_text","arguments":{"text":"hello"}}}'
```

### 3.4 截图解析（Python）

```python
import json, base64

# 解析截图 JSON → 保存为图片
with open('screenshot.json') as f:
    data = json.load(f)

# 注意：数据结构是 content[0]['data']，不是 structuredContent
content = data['result']['content'][0]
img_data = base64.b64decode(content['data'])

with open('screen.jpg', 'wb') as f:
    f.write(img_data)
print(f"图片已保存，类型: {content['type']}")
```

### 3.5 OCR 坐标提取（Python）

```python
import json

# 解析 OCR 结果 → 获取文字坐标
with open('ocr_result.json') as f:
    data = json.load(f)

text = data['result']['content'][0]['text']
ocr = json.loads(text)

# 遍历所有识别到的文字
for item in ocr['texts']:
    print(f"文字: {item['text']}, 点击坐标: ({item['tap']['x']}, {item['tap']['y']})")

# 查找特定文字
for item in ocr['texts']:
    if '领取奖励' in item['text']:
        print(f"找到! 坐标: ({item['tap']['x']}, {item['tap']['y']})")
        break
```

### 3.6 重要注意事项

1. **截图数据结构**：`data['result']['content'][0]['data']` 是 base64 图片，不是 `structuredContent`
2. **无障碍树限制**：WebView 内的按钮无法通过 `tap_element` 访问，必须用 OCR 获取坐标
3. **坐标系统**：iPhone 13 mini 屏幕 375×812，坐标原点左上角
4. **ID 递增**：每次请求的 `id` 字段需要递增，避免冲突
5. **网络延迟**：每次操作后建议等待 2-3 秒再截图确认

---

## 四、闲鱼币任务完整流程

### 4.1 导航路径

```
首页 → 底部"我的"(331,768) → "闲鱼币"(100,695) → "赚更多"(336,515) → 任务列表
```

### 4.2 每日任务清单

| 任务 | 奖励 | 次数 | 状态 |
|------|------|------|------|
| 看15秒视频领奖励 | +100币 +3步 | 4次 | 需每日完成 |
| 看视频领奖励 | +100币 +3步 | 4次 | 需每日完成 |
| 观看视频领取奖励 | +300币 +9步 | 3次 | 需每日完成 |
| 去浏览福利好物 | +80币 +3步 | 1次 | 需每日完成 |
| 去浏览全新好物 | +80币 +3步 | 1次 | 需每日完成 |
| 累积任务奖励 | +100/+300/+500 | 10次 | 自动累计 |

**每日预计收益**：约 2000-2800 闲鱼币（含加成）

### 4.3 视频类任务流程（核心）

```
步骤1: 点击"去完成" → 进入广告页面
步骤2: 等待广告加载（约3-5秒）
步骤3: 看到"Xs | 跳过"倒计时（通常29秒）
步骤4: 等待倒计时结束
步骤5: 点击右上角"跳过"(340,71)
步骤6: 弹出"温馨提示"弹窗
步骤7: 点击"坚持退出"(186,543) ← 用OCR精确定位
步骤8: 回到任务列表
步骤9: 点击"领取奖励"(319,406) ← 用OCR精确定位
步骤10: 重复步骤1-9直到任务完成
```

### 4.4 浏览类任务流程

```
步骤1: 点击"去完成" → 进入商品浏览页面
步骤2: 看到"滑动浏览Xs"提示
步骤3: 不断下滑浏览（fromY=600, toY=100, duration=300）
步骤4: 滑到底显示"没有更多内容啦"
步骤5: 点左上角返回(56,71)
步骤6: 回到任务列表
步骤7: 点击"领取奖励"
```

**关键**：浏览类任务必须持续滑动，光等待倒计时不会减少！

### 4.5 关键坐标表

| 元素 | 坐标 | 说明 | 获取方式 |
|------|------|------|----------|
| 我的 | (331, 768) | 底部导航栏 | OCR |
| 闲鱼币 | (100, 695) | 我的页面入口 | OCR |
| 赚更多 | (336, 515) | 闲鱼币页面右侧 | OCR |
| 跳过 | (340, 71) | 广告页面右上角 | 固定 |
| 坚持退出 | (186, 543) | 弹窗底部文字 | **OCR精确** |
| 领取奖励 | (319, 406) | 任务列表奖励按钮 | **OCR精确** |
| 返回箭头 | (56, 71) | 左上角返回 | 固定 |
| 弹窗X按钮 | (187, 620) | 底部弹窗关闭 | 固定 |
| 我要减广告时长 | (187, 496) | 广告弹窗按钮 | OCR |
| 下滑关闭App Store | fromY=100, toY=600 | 手势操作 | 用户指导 |

### 4.6 异常处理方案

| 异常场景 | 处理方法 | 优先级 |
|----------|----------|--------|
| "温馨提示"弹窗 | 点"坚持退出"(186,543)，**不要点**"去领取奖励" | 高 |
| "恭喜获得奖励"弹窗 | **不要点**"上滑或点击领取"，等倒计时结束 | 高 |
| App Store/iTunes错误 | **下滑关闭**(fromY=100, toY=600)，等10秒 | 高 |
| 被跳转到微信 | Home键 → kill_app → launch_app | 中 |
| 被跳转到支付宝 | 点"取消" → 返回箭头 → 无效则Home+kill+relaunch | 中 |
| "奖励已领取\|跳过" | 直接点"跳过"(340,71)完成任务 | 高 |
| 返回按钮无效 | 多试几次，或Home+kill+relaunch | 中 |
| 弹窗关不掉 | 用OCR获取精确坐标再点 | 中 |

### 4.7 奖励计算规则

- 每个视频任务：+100币 + 3步（闲鱼币游戏步数）
- 收益加成：+10%（签到收益加成）
- 实际每次领取约 **+220币**（含加成）
- 浏览类任务：+80币 + 3步
- 累积奖励：+100（3次）、+300（6次）、+500（10次）

---

## 五、聊天记录关键节点总结

### 5.1 会话时间线

| 时间 | 事件 | 关键决策 |
|------|------|----------|
| 10月6日 开始 | 用户提出需求 | 用MCP控制闲鱼做任务，不注入插件 |
| 10月6日 初期 | 连接MCP，测试工具 | 发现46个工具可用，设备iPhone 13 mini |
| 10月6日 导航 | 首页→我的→闲鱼币→赚更多 | 学会用OCR定位WebView内按钮 |
| 10月6日 第一次尝试 | 点击"去完成"进入广告 | 遇到"再逛45秒后可领奖"弹窗 |
| 10月6日 用户纠正① | "你要点击我要减广告时长" | 学会点击广告弹窗按钮 |
| 10月6日 用户纠正② | "你还要继续下滑操作模拟真人" | 学会滑动浏览广告 |
| 10月6日 用户纠正③ | "有完成点完成，有X按X有箭头按箭头" | 学会识别页面元素并操作 |
| 10月6日 用户纠正④ | "奖励已领取就可以跳过了" | 学会看到"奖励已领取\|跳过"时点跳过 |
| 10月6日 用户纠正⑤ | "App Store页面可以下滑出来，停留10秒" | 学会下滑关闭App Store错误页面 |
| 10月6日 用户纠正⑥ | "你要滑动浏览啊" | 学会浏览类任务必须持续滑动 |
| 10月6日 完成 | 所有任务完成 | 闲鱼币5560→8323，+2763币 |
| 10月6日 总结 | 用户要求总结规则 | 输出规则文档 |
| 10月6日 记录 | 用户要求写MD文件 | 保存闲鱼币每日任务规则.md |
| 10月8日 交接 | 用户要求写交接文档 | 本文档 |

### 5.2 用户关键指导（原话）

1. **"这个才是闲鱼币的做任务系列你要做的是看15秒视频领奖励"**
   - 明确了任务目标

2. **"现在显示我要减广告时长你需要点击，然后等待10秒多时间继续返回"**
   - 教会了广告弹窗处理流程

3. **"你是要去点击它"**
   - 纠正我没有真正点击按钮的问题

4. **"你还要继续下滑操作就是模拟真人发生的事情啊"**
   - 教会了需要模拟真人滑动浏览

5. **"有完成点完成，有X按钮就按有箭头按钮会按"**
   - 教会了灵活识别页面元素

6. **"有说：奖励已领取证明就可以跳过了看到了吗可以点击跳过了"**
   - 教会了"奖励已领取\|跳过"的处理方式

7. **"如果看到有App Store的页面你可以下滑出来的停留数10秒左右"**（说了两遍）
   - 教会了App Store错误页面的处理方式

8. **"你要滑动浏览啊"**
   - 纠正了浏览类任务必须持续滑动

9. **"你认真看看"**
   - 提醒我仔细检查任务进度

### 5.3 最终成果

| 指标 | 数值 |
|------|------|
| 起始闲鱼币 | 5560 |
| 最终闲鱼币 | 8323 |
| 总收益 | +2763 币 |
| 看15秒视频领奖励 | 4/4 ✅ |
| 看视频领奖励 | 4/4 ✅ |
| 观看视频领取奖励 | 3/3 ✅ |
| 去浏览福利好物 | 完成 ✅ |
| 累积任务奖励 | 10/10 ✅ |
| +100累积奖励 | 已领取 ✅ |
| +300累积奖励 | 已领取 ✅ |
| +500累积奖励 | 已领取 ✅ |

---

## 六、踩坑记录与经验教训

### 6.1 重大踩坑

#### 坑1：Accessibility Tree 无法访问 WebView 内容
- **现象**：`tap_element` 找不到广告页面内的按钮
- **原因**：广告页面是 WebView 渲染的，不在 iOS 无障碍树中
- **解决**：使用 `ocr_screen` 获取文字坐标，再用 `tap_screen` 点击
- **教训**：凡是非原生 UI 元素，一律用 OCR

#### 坑2：截图数据结构搞错
- **现象**：`data['result']['structuredContent']['image']` 报错
- **原因**：实际结构是 `data['result']['content'][0]['data']`
- **解决**：从 content 数组取 base64 数据
- **教训**：先打印完整 JSON 结构再解析

#### 坑3：弹窗关不掉，反复点击返回无效
- **现象**：点击返回箭头5次还在广告页面
- **原因**：WebView 模态弹窗会拦截返回事件
- **解决**：等待倒计时结束 + 点"跳过" + 点"坚持退出"
- **教训**：持久化模态弹窗不能用返回键关闭，需要完成互动要求

#### 坑4：被广告跳转到第三方APP
- **现象**：点击广告后跳转到微信/支付宝/App Store
- **原因**：广告设计了跳转陷阱
- **解决**：
  - 微信/支付宝：Home → kill → relaunch
  - App Store：下滑关闭（fromY=100, toY=600）+ 等10秒
- **教训**：广告中的"领取""立即下载"都是陷阱，绝对不能点

#### 坑5：浏览类任务倒计时不走
- **现象**：等了30秒"滑动浏览10s"还是10秒
- **原因**：必须持续滑动浏览，倒计时才会减少
- **解决**：每1-2秒滑动一次，直到倒计时结束
- **教训**：浏览类任务 = 持续滑动，不是等待

#### 坑6：坐标不精确导致点击无效
- **现象**：点击"领取奖励"没反应
- **原因**：估计坐标有偏差
- **解决**：用 OCR 获取精确坐标（如 319, 406）
- **教训**：关键按钮一律用 OCR 定位

### 6.2 核心经验

1. **OCR 是王道**：WebView 内的所有交互都依赖 OCR 坐标
2. **模拟真人**：滑动、等待、点击节奏要像真人
3. **广告陷阱识别**：所有"立即领取""下载领取"都是陷阱
4. **异常恢复**：Home+kill+relaunch 是万能恢复手段
5. **用户指导至关重要**：很多规则是用户一步步教出来的

---

## 七、文件清单

### 7.1 项目文件

| 文件 | 说明 |
|------|------|
| `闲鱼币每日任务规则.md` | 每日任务操作规则（精简版） |
| `iOS_MCP_闲鱼币自动化_交接文档.md` | 本文档（完整版） |
| `screenshot.json` | 截图原始JSON（临时文件） |
| `ocr_result.json` | OCR识别结果（临时文件） |
| `screen_*.jpg` | 各步骤截图（约50+张） |

### 7.2 截图文件列表（部分）

```
screen1.jpg          - 初始闲鱼聊天界面
screen2.jpg          - 返回消息页
screen3.jpg          - 闲鱼币页面
screen4.jpg          - 游戏页面
screen5.jpg          - 消除游戏
screen6.jpg          - 道具弹窗
screen7.jpg          - 广告弹窗
screen8.jpg          - 关闭弹窗后
screen9.jpg          - 任务列表
screen10.jpg         - 视频加载
screen_ad*.jpg       - 各次广告页面
screen_claimed*.jpg  - 领取奖励后
screen_final.jpg     - 最终结果
...（共50+张）
```

---

## 八、后续优化方向

### 8.1 自动化脚本化
- 将完整流程写成 Python/Shell 脚本
- 加入循环逻辑自动重复任务
- 加入异常自动恢复机制

### 8.2 定时执行
- 使用 cron 或 launchd 设置每日自动执行
- 建议在闲鱼刷新任务后（通常凌晨0点）执行

### 8.3 智能识别优化
- 用 OCR 动态识别任务按钮位置（不依赖固定坐标）
- 加入图像识别判断当前页面状态
- 自动判断任务完成状态

### 8.4 多任务并行
- 同时处理多个任务类型
- 智能选择最优任务执行顺序

### 8.5 日志与监控
- 记录每次执行的详细日志
- 统计每日收益
- 异常时发送通知

### 8.6 已知待解决问题
1. **"看视频领奖励"模态弹窗**：有时"坚持退出"按钮点击无效，需要多次尝试
2. **广告页面跳转**：部分广告会强制跳转第三方APP，需要自动恢复
3. **坐标漂移**：APP更新后坐标可能变化，需要动态OCR定位
4. **网络稳定性**：MCP连接偶尔断开，需要重连机制

---

## 附录A：完整操作流程伪代码

```
function 完成每日闲鱼币任务():
    // 导航到任务列表
    launch_app("com.taobao.fleamarket")
    sleep(5)
    tap(331, 768)  // 我的
    sleep(2)
    tap(100, 695)  // 闲鱼币
    sleep(3)
    tap(336, 515)  // 赚更多
    sleep(3)
    
    // 循环完成所有任务
    while 有未完成的任务():
        任务 = 获取下一个任务()
        
        if 任务.类型 == "视频":
            完成视频任务(任务)
        elif 任务.类型 == "浏览":
            完成浏览任务(任务)
        
        // 检查是否有可领取的奖励
        if 有"领取奖励"按钮():
            点击领取()
        
        // 检查累积奖励
        if 累积奖励可领取():
            点击领取累积奖励()

function 完成视频任务(任务):
    tap(任务.去完成按钮)
    sleep(5)
    
    // 处理广告页面
    while 在广告页面():
        screenshot = 截图()
        
        if 看到"跳过"按钮():
            等待倒计时结束()
            tap(340, 71)  // 跳过
        elif 看到"温馨提示"弹窗():
            tap(186, 543)  // 坚持退出（OCR定位）
        elif 看到App Store错误():
            swipe(187, 100, 187, 600)  // 下滑关闭
            sleep(10)
        elif 被跳转到其他APP():
            press_home()
            kill_app("com.taobao.fleamarket")
            launch_app("com.taobao.fleamarket")
            重新导航到任务()
            break
        else:
            sleep(5)

function 完成浏览任务(任务):
    tap(任务.去完成按钮)
    sleep(3)
    
    // 持续滑动浏览
    while 倒计时 > 0():
        swipe(187, 600, 187, 100, 300)
        sleep(1)
    
    // 返回任务列表
    tap(56, 71)  // 返回箭头
    sleep(2)
```

---

## 附录B：MCP 工具完整列表

```
1.  tap_screen          - 点击屏幕坐标
2.  swipe_screen        - 滑动屏幕
3.  long_press          - 长按
4.  double_tap          - 双击
5.  drag_and_drop       - 拖拽
6.  press_home          - 按Home键
7.  press_power         - 按电源键
8.  press_volume_up     - 音量+
9.  press_volume_down   - 音量-
10. toggle_mute         - 静音切换
11. wake_and_home       - 唤醒+Home
12. input_text          - 输入文字
13. type_text           - 打字
14. press_key           - 按键
15. screenshot          - 截图
16. get_screen_info     - 屏幕信息
17. launch_app          - 启动APP
18. kill_app            - 杀进程
19. list_apps           - 列出APP
20. list_running_apps   - 运行中APP
21. get_frontmost_app   - 前台APP
22. get_app_info        - APP信息
23. install_app         - 安装APP
24. uninstall_app       - 卸载APP
25. get_ui_elements     - 获取UI元素
26. get_element_at_point- 坐标处元素
27. tap_element         - 点击元素
28. wait_for_element    - 等待元素
29. wait_for_disappear  - 等待消失
30. ocr_screen          - OCR识别
31. describe_screen     - 描述屏幕
32. get_clipboard       - 读剪贴板
33. set_clipboard       - 写剪贴板
34. list_dir            - 列目录
35. read_file           - 读文件
36. write_file          - 写文件
37. get_syslog          - 系统日志
38. get_crash_logs      - 崩溃日志
39. read_crash_log      - 读崩溃日志
40. get_brightness      - 获取亮度
41. set_brightness      - 设置亮度
42. get_volume          - 获取音量
43. set_volume          - 设置音量
44. get_device_info     - 设备信息
45. open_url            - 打开URL
46. run_command         - 执行Shell命令
```

---

> **文档结束**
> 
> 如有疑问，请参考聊天记录原始文件：
> `/Users/macmini/.qoder-cn/cache/projects/IOS-MCP-c68001a8/conversation-history/task-b4c/task-b4c.jsonl`
