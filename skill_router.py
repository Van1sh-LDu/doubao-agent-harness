# -*- coding: utf-8 -*-
"""Skill 自动路由：先把用户问题分类，再判断它具体要什么结果，最后从内置技能中选适配解决它的 skill。

设计目标（对应产品里的自动识别 Skill）：
1. 先理解问题本身，而不是看到“自审 / 复述 / 自述 / 打包”这类流程词就乱套总入口；
2. 每个请求输出：问题类别（category）+ 具体问题摘要（problem）+ 命中依据（terms）；
3. 候选技能来自“类别主技能 / 次技能 + 全部技能的关键词/描述匹配”，带类别先验与证据门槛；
4. 没有足够适配的专业技能时返回 skill=None，不再无条件兜底 poteto-mode；
5. 显式点名技能（group:folder、/name、独特技能名、用 X 技能）永远优先。
"""
from __future__ import annotations

import re
from typing import Any


def _cat(cat_id: str, label: str, patterns: list[str], primary: list[str] | None = None,
         secondary: list[str] | None = None, tertiary: list[str] | None = None,
         regexes: list[tuple[str, str]] | None = None, note: str = "") -> dict:
    return {
        "id": cat_id,
        "label": label,
        "patterns": [p.lower() for p in patterns],
        "primary": list(primary or []),
        "secondary": list(secondary or []),
        "tertiary": list(tertiary or []),
        "regexes": [(p, label) for p, label in (regexes or [])],
        "note": note,
    }


# ---------------------------------------------------------------------------
# 问题分类体系：每类包含“属于这一类的问题表达”“适配解决这一类问题的 skill”
# primary 的顺序代表该类内部优先级：第 1 个是最典型承接技能，依次递减。
# ---------------------------------------------------------------------------
CATEGORIES: list[dict] = [
    _cat(
        "bugfix", "故障排查/修复",
        ["排查bug", "修复bug", "修bug", "bug", "故障", "报错", "崩溃", "闪退", "不工作", "没反应",
         "异常", "调试", "debug", "定位问题", "性能回归", "卡死", "失败原因", "修一下", "修好",
         "修复", "排错", "出错", "问题排查", "无法启动", "打不开", "启动失败", "运行失败", "白屏",
         "黑屏", "报错信息", "错误日志", "找不到原因", "不生效", "失效", "bug修复", "修这个",
         "排查一下", "定位bug", "跑不起来", "编译失败", "构建失败", "测试失败", "程序崩溃",
         "排查内存", "排查性能", "内存泄漏", "内存泄漏排查", "内存占用过高"],
        ["matt:diagnosing-bugs", "superpowers:systematic-debugging", "addy:debugging-and-error-recovery"],
        ["potato:principle-fix-root-causes", "matt:tdd", "addy:test-driven-development"],
        regexes=[
            (r"(修|修复|排查|定位|解决).{0,8}(报错|崩溃|闪退|bug|异常|问题|故障|失败)", "排错/修复问题"),
            (r"(排查|诊断|定位).{0,8}(内存|泄漏|占用|性能|卡顿)", "排查性能/内存问题"),
            (r"(为什么|为何|怎么).{0,8}(崩溃|报错|失败|闪退)", "故障原因排查"),
        ],
    ),
    _cat(
        "testing", "测试/TDD/验收",
        ["单元测试", "回归测试", "测试驱动", "先写测试", "写测试", "补测试", "加测试", "tdd", "test",
         "验收", "验证一下", "完成前验证", "跑测试", "测试用例", "红绿重构", "test-first",
         "regression test", "自动化测试", "集成测试", "端到端测试", "e2e", "pytest", "jest", "vitest",
         "写个测试", "补个测试", "跑一下测试"],
        ["matt:tdd", "addy:test-driven-development", "superpowers:test-driven-development"],
        ["superpowers:verification-before-completion", "addy:browser-testing-with-devtools",
         "potato:principle-prove-it-works"],
    ),
    _cat(
        "full_audit", "全软件自审/质量审计",
        ["自审好整个软件", "自审整个软件", "全软件自审", "整个软件自审", "软件自审", "自审整个项目",
         "自审整个工程", "全量自审", "全面自审软件", "质量审计", "全仓审计", "软件质量审查",
         "整个工程检查", "整个项目自审", "全项目自审", "自审一遍整个", "全面检查整个软件",
         "审查整个项目", "审计整个项目", "工程审计"],
        ["ponytail:ponytail-audit", "addy:code-review-and-quality", "matt:code-review"],
        ["ponytail:ponytail-review", "ponytail:ponytail", "addy:code-simplification"],
        regexes=[(r"(自审|审计|全面检查|质量审查).{0,10}(整个软件|整个项目|整个工程|全仓|整个仓库|全项目)", "整仓/整软件质量审计")],
    ),
    _cat(
        "refactor", "代码整理/重构/精简",
        ["代码整理", "整理代码", "整理一下代码", "整理好代码", "代码整齐", "代码整整齐", "代码弄整齐",
         "重构代码", "重构一下", "重构", "精简代码", "代码精简", "清理代码", "死代码", "冗余代码",
         "技术债", "技术债务", "臃肿审计", "冗余审计", "代码瘦身", "代码简化", "简化代码",
         "减少复杂度", "降低复杂度", "代码整洁", "整理项目", "清理项目", "代码维护", "整理工程",
         "代码整一下", "把代码整理"],
        ["addy:code-simplification", "ponytail:ponytail", "ponytail:ponytail-audit", "ponytail:ponytail-debt"],
        ["matt:code-review", "addy:code-review-and-quality"],
        regexes=[(r"(整理|清理|精简|简化|重构).{0,8}(代码|项目|工程|模块|仓库)", "代码/项目整理重构")],
    ),
    _cat(
        "code_review", "代码审查/评审",
        ["代码审查", "代码评审", "review代码", "审查代码", "评审代码", "检查代码", "代码审查一下",
         "审查一下", "审查这段", "评审一下", "cr一下", "code review", "review this code",
         "审查一下代码", "评审代码质量", "多轴审查", "pr审查", "审查pr", "检查这段代码",
         "检查代码质量", "代码质量检查", "审查代码质量", "代码走查", "评审改动", "审查改动",
         "代码自审", "代码审计", "自审代码", "代码自查"],
        ["matt:code-review", "addy:code-review-and-quality", "ponytail:ponytail-review"],
        ["superpowers:requesting-code-review", "superpowers:receiving-code-review"],
        regexes=[(r"(审查|评审|检查|review|自审|审计).{0,6}(代码|改动|diff|pr|质量)", "代码/改动审查")],
    ),
    _cat(
        "requirements", "需求澄清/梳理/访谈",
        ["需求澄清", "澄清需求", "梳理需求", "细化需求", "深化需求", "明确需求", "需求不够",
         "需求访谈", "采访我", "问我问题", "追问我", "盘问我", "拷问", "压力测试方案", "挑战假设",
         "对抗性审查", "多模型评审", "grill", "interview me", "clarify requirements", "需求分析",
         "prd", "规格文档", "写spec", "需求文档", "规格说明", "需求写清", "改写提示", "完善需求",
         "补充需求", "验收标准", "需求评审", "需求拆解成规格", "访谈我", "深挖需求", "需求梳理"],
        ["addy:interview-me", "matt:grill-me", "potato:sharpen", "matt:to-spec", "matt:grilling"],
        ["matt:grill-with-docs", "matt:to-questionnaire", "addy:idea-refine"],
    ),
    _cat(
        "ideation", "头脑风暴/方案发散",
        ["头脑风暴", "方案脑暴", "发散方案", "多想几个方案", "灵感", "点子", "创意方案", "方案发散",
         "多想几个思路", "brainstorm", "方案探索", "多个方案", "方案对比", "候选方案"],
        ["superpowers:brainstorming", "addy:idea-refine", "potato:arena"],
        ["potato:principle-exhaust-the-design-space", "matt:grill-me"],
    ),
    _cat(
        "planning", "计划拆解/项目管理",
        ["拆解任务", "任务拆解", "拆成任务", "拆工单", "拆任务", "拆分任务", "实施计划", "执行计划",
         "写计划", "写实施计划", "计划一下", "路线图", "里程碑", "排期", "大项目规划", "多步骤计划",
         "任务清单", "tickets", "roadmap", "breakdown", "wayfinder", "长期计划", "工单", "排计划",
         "项目计划", "分步骤计划", "规划一下", "开发任务", "任务规划", "帮我规划", "工作拆解",
         "规划任务", "开发计划", "项目规划"],
        ["addy:planning-and-task-breakdown", "superpowers:writing-plans", "matt:to-tickets"],
        ["superpowers:executing-plans", "matt:wayfinder", "potato:figure-it-out"],
    ),
    _cat(
        "architecture", "架构/模块/系统设计",
        ["架构设计", "系统架构", "技术选型", "模块设计", "模块边界", "深模块", "代码设计", "领域模型",
         "数据类型设计", "函数签名", "解耦", "模块拆分", "重构架构", "架构优化", "代码架构",
         "architecture", "module design", "重构项目结构", "系统设计", "架构方案", "类型设计",
         "先设计类型", "模块结构", "代码架构优化", "模块解耦", "架构改进"],
        ["matt:codebase-design", "matt:improve-codebase-architecture", "potato:architect"],
        ["matt:domain-modeling", "addy:spec-driven-development", "potato:reframe"],
    ),
    _cat(
        "api_integration", "接口/API/联网集成设计",
        ["接入网络", "联网功能", "加上联网", "加个联网", "接入api", "接第三方", "第三方api", "第三方接口",
         "外部接口", "网络接口", "接口集成", "api集成", "api设计", "api 设计", "接口设计", "接口契约",
         "openapi", "协议设计", "接口规范", "接入第三方", "对接接口", "接口对接", "设计接口",
         "接支付接口", "接sdk", "接入sdk", "接入网站", "接网站", "软件接入", "联网", "调用api",
         "api调用", "接入服务", "对接网站", "接入第三方服务", "接外部服务", "调用接口"],
        ["addy:api-and-interface-design", "matt:implement", "potato:architect"],
        ["matt:codebase-design", "addy:security-and-hardening"],
    ),
    _cat(
        "feature_impl", "功能实现/开发",
        ["实现功能", "实现一个功能", "开发功能", "新增功能", "加个功能", "加一个功能", "实现一个",
         "写一个", "开发一个", "接入", "集成", "加一个接口", "新增接口", "写接口", "后端接口",
         "加功能", "做功能", "实现需求", "落地实现", "写代码", "代码实现", "开发一个模块",
         "实现这个", "做一个功能", "新增模块", "添加功能", "增加功能", "添加一个", "加上一个",
         "实现一段逻辑", "补一个函数", "加一个方法", "实现登录", "实现注册"],
        ["matt:implement", "addy:incremental-implementation", "matt:implement-spec",
         "addy:frontend-ui-engineering"],
        ["matt:tdd", "addy:spec-driven-development", "potato:architect"],
        regexes=[(r"(加|增加|新增|添加|实现|开发|写)(一个|个)?.{0,10}(功能|接口(?!文档)|模块|方法|函数|逻辑)", "实现/新增功能")],
    ),
    _cat(
        "frontend_feature", "前端页面/组件功能开发",
        ["加一个页面", "加个页面", "新增页面", "新增一个页面", "做一个页面", "做个页面", "写一个页面",
         "写个页面", "新页面", "登录页", "登录页面", "注册页", "注册页面", "页面组件", "前端组件",
         "组件开发", "加一个组件", "加个组件", "加一个按钮", "加个按钮", "弹窗", "弹层", "表单",
         "前端功能", "前端页面", "前端代码", "前端开发", "前端实现", "改页面", "页面样式", "交互功能",
         "实现界面", "做个界面", "写个界面", "react", "vue", "vite", "tailwind", "shadcn",
         "html页面", "静态页面", "web页面", "网页应用", "前端项目", "改样式", "样式调整",
         "改一下样式", "页面布局", "前端改版", "前端页面实现", "登录注册", "加个登录", "加登录",
         "用户登录", "设置页", "设置页面", "侧边栏", "刷新按钮", "可拖动", "可拖拽", "设置面板",
         "拖动侧边栏", "侧栏"],
        ["uiux:doubao-coding-develop-frontend-features", "addy:frontend-ui-engineering", "matt:implement"],
        ["uiux:html", "uiux:ui-styling", "uiux:shadcn-ui", "uiux:gemini-frontend-design",
         "addy:incremental-implementation"],
        regexes=[(r"(加|增加|新增|添加|实现|开发|写|做)(一个|个)?.{0,8}(页面|组件|弹窗|表单|按钮)", "新增/实现页面组件")],
    ),
    _cat(
        "ui_prototype", "多方案 UI 原型",
        ["多方案ui", "多方案 ui", "ui原型", "原型方案", "多版本ui", "多个ui版本", "多个ui方案",
         "多个界面版本", "界面多方案", "ui多方案", "视觉选择器", "ui变体", "原型对比",
         "多方案原型", "多个界面方案", "多个设计方案"],
        ["uiux:ui-prototype"],
        ["uiux:doubao-ui-design", "uiux:ui-ux-pro-max"],
        regexes=[(r"(多方案|多版本|多个).{0,6}(ui|界面|原型|设计方案)", "多方案/多版本 UI 原型")],
    ),
    _cat(
        "ui_design", "界面/网页/视觉设计",
        ["ui设计", "ui/ux", "界面设计", "网页设计", "网站设计", "官网设计", "官网首页", "网站首页",
         "落地页", "landing page", "landing", "dashboard", "仪表盘", "后台界面", "b端后台", "b 端后台",
         "app界面", "小程序界面", "h5设计", "h5页面", "活动页", "数据大屏", "设计展板", "可运行原型",
         "原型设计", "原型方案", "ui原型", "多方案ui", "多版本ui", "多个ui方案", "界面改版", "页面改版", "视觉改版", "重新设计界面", "重新设计页面", "重新设计网页",
         "重做网站", "重做界面", "重做页面", "页面设计", "视觉设计", "配色方案", "设计风格", "设计感",
         "界面还原", "网页制作", "做网页", "做一个网页", "生成网站", "做一个网站", "设计稿", "ui原型",
         "高保真", "视觉方案", "界面方案", "设计一个网站", "设计一个页面", "页面重新设计",
         "品牌官网", "企业官网", "做官网", "做网站", "建网站", "搭建网站", "网页原型", "高保真原型",
         "交互原型", "可交互原型", "页面原型", "登录页设计", "注册页设计", "首页设计", "详情页设计"],
        ["uiux:doubao-ui-design", "uiux:ui-ux-pro-max", "uiux:ui-prototype", "uiux:hallmark",
         "uiux:gemini-frontend-design"],
        ["uiux:ui-styling", "uiux:design-system", "uiux:html", "uiux:design",
         "addy:frontend-ui-engineering"],
        regexes=[
            (r"设计.{0,6}(页面|界面|网页|登录页|首页|原型|网站|dashboard|仪表盘)", "设计页面/界面/网站"),
            (r"(登录页|注册页|首页|详情页|列表页|个人中心).{0,4}设计", "设计登录/注册/页面"),
        ],
    ),
    _cat(
        "ui_audit", "UI 打磨/界面自审/排版检查",
        ["ui自审", "ui 自审", "界面自审", "逐页自审", "ui审查", "ui 审查", "界面审查", "前端审查",
         "ui打磨", "ui 打磨", "界面打磨", "细节打磨", "ui评审", "ui 评审", "界面评审", "设计审计",
         "设计审查", "ui审计", "界面审计", "排版检查", "间距检查", "字距检查", "字号检查", "字体检查",
         "字体大小", "字距", "字体不对", "间距不对", "间距", "字距不对", "对齐问题", "圆角",
         "布局偏移", "页面跳动", "内容跳动", "元素抖动", "长文本溢出", "溢出", "文字重叠", "组件重叠",
         "显示不全", "显示不完全", "字没显示全", "字没显示完全", "字被截断", "文字被截断", "被截断",
         "看不全", "被遮挡", "挡住字", "遮挡", "ui压力测试", "界面边界测试", "极端数据测试", "视觉走查",
         "逐页检查", "排版问题", "字距和行距", "字距和字体", "字号和间距", "字体和间距", "ui细节",
         "界面细节", "微交互", "组件细节", "界面检查", "页面检查", "ui检查", "字号", "行距",
         "字没显示", "文字没显示", "字体显示", "布局检查", "界面上的文字", "文字放大", "字号放大",
         "放大文字", "文字大小", "字号太小", "字太小", "字太大", "字体模糊", "文字模糊", "界面模糊",
         "标题文字被截断", "文字截断", "文字被挡住"],
        ["uiux:impeccable"],
        ["uiux:break-ui", "uiux:fix-layout-shift", "uiux:emil-design-eng", "uiux:inspect-in-devtools",
         "uiux:a11y-debugging", "uiux:liquid-glass", "uiux:mobile-native"],
        regexes=[
            (r"(间距|字距|字号|字体|排版|行距).{0,6}(不对|有问题|检查|统一|调整|改|优化|显示)", "间距/字号排版问题"),
            (r"(字|文字|文本|内容).{0,4}(没显示全|没显示完全|显示不全|被截断|被遮挡|看不全|没显示)", "文字显示不全"),
            (r"(自审|审查|检查).{0,4}(页面|界面|网页|ui)", "界面自审/检查"),
        ],
    ),
    _cat(
        "ui_style", "界面风格/设计系统/去AI味",
        ["液态玻璃", "liquid glass", "liquid-glass", "玻璃拟态", "毛玻璃", "fluidglass", "冰瓷glass",
         "apple风格", "苹果设计", "ios设计", "macos设计", "流体动效", "物理动效", "弹簧动效",
         "设计系统", "design system", "设计规范", "设计token", "token架构", "组件库规范", "shadcn",
         "ui样式", "样式指南", "主题样式", "界面去ai味", "ui去ai味", "网页去ai味", "页面去ai味",
         "网站去ai味", "界面像ai", "网页像ai", "ui像ai", "界面太丑", "网页太丑", "ui太丑",
         "界面太模板", "界面没设计感", "界面设计感差", "重做界面", "vibecoded", "品牌设计规范库",
         "设计品味", "多方案ui", "多个ui版本", "ui多方案", "视觉选择器", "移动端原生感", "手机端体验",
         "网页设计感", "网站设计感", "页面设计感", "ui组件库", "选组件库", "组件库推荐",
         "design.md", "design.md规范", "生成design.md", "design.md文件", "提取设计规范"],
        ["uiux:liquid-glass", "uiux:apple-design", "uiux:design-system", "uiux:unslop", "uiux:ui-styling",
         "uiux:shadcn-ui", "uiux:awesome-design-md", "uiux:google-design-md"],
        ["uiux:design-md", "uiux:taste-design", "uiux:mobile-native", "uiux:pick-ui-library",
         "uiux:brand", "uiux:extract-design-md", "uiux:hallmark"],
    ),
    _cat(
        "visual_asset", "海报/品牌/配图/图片生成",
        ["海报", "poster", "logo", "logo设计", "封面", "banner", "横幅", "品牌设计", "品牌视觉",
         "品牌规范", "品牌物料", "品牌指南", "视觉企划", "主视觉", "活动视觉", "插画", "配图",
         "生成图片", "做一张图", "画一张", "修图", "扩图", "风格转换", "电商视觉", "文旅ip",
         "视觉ip", "生成头像", "图片编辑", "图片生成", "图标设计", "做图标", "生成图标", "海报设计",
         "banner设计", "封面设计", "品牌logo", "视觉设计", "做一套视觉", "品牌色", "品牌识别"],
        ["uiux:design", "uiux:doubao-creative-design", "uiux:banner-design", "uiux:brand",
         "uiux:doubao-visual-creative"],
        ["uiux:awesome-design-md", "uiux:awesome-design-md", "uiux:slides"],
    ),
    _cat(
        "motion", "动效/动画/手势",
        ["动画", "动效", "过渡动画", "转场动画", "微动画", "交互动效", "交互动画", "手势", "拖拽手势",
         "滑动手势", "弹簧动效", "弹簧动画", "视差滚动", "视差效果", "滚动驱动动画", "滚动动画",
         "关键帧", "animate", "animation", "motion", "parallax", "transition", "动画编排",
         "动画节奏", "做一个动画", "做个动画", "加个动效", "动画设计"],
        ["uiux:animate", "uiux:emil-design-eng", "uiux:apple-design"],
        ["uiux:choreograph", "uiux:gestures", "uiux:interrupt-ui", "uiux:remove-animations",
         "uiux:find-animation-opportunities", "uiux:animate-expo", "uiux:nano-banana-parallax",
         "uiux:animation-vocabulary", "uiux:emil-design-eng"],
    ),
    _cat(
        "motion_perf", "动画性能/动效优化",
        ["动画性能", "掉帧", "帧率低", "帧率不够", "帧预算", "动画卡顿", "动画流畅度", "优化动画",
         "动画优化", "动画太卡", "动画掉帧", "帧率", "流畅度", "fps低", "掉帧严重"],
        ["uiux:animation-performance", "uiux:improve-animations", "uiux:review-animations"],
        ["uiux:interrupt-ui", "uiux:choreograph", "uiux:impeccable"],
        regexes=[(r"(优化|改善|提升|提高).{0,6}(动画|动效|流畅度|帧率)", "优化动画/动效性能")],
    ),
    _cat(
        "scientific_viz", "科研绘图/论文图表",
        ["论文配图", "论文图表", "科研绘图", "期刊图表", "出版级图表", "科研图表", "多面板图", "科研可视化",
         "matplotlib", "seaborn", "plotly", "出版级图片", "论文插图", "期刊配图", "sci图表"],
        ["data:scientific-visualization", "data:visualization-builder"],
        ["uiux:doubao-visualization"],
        regexes=[(r"(论文|科研|期刊|出版|sci).{0,10}(图表|绘图|配图|插图)", "论文/科研图表")],
    ),
    _cat(
        "dataviz", "数据可视化/图表/图解",
        ["数据可视化", "可视化", "图表", "柱状图", "折线图", "饼图", "信息图", "流程图", "架构图",
         "关系图", "时间线", "图解", "动态演示", "echarts", "指标图", "看板图表", "可视化图表",
         "画个图", "数据图", "统计图", "画个图表", "做个图表", "数据看板图"],
        ["uiux:doubao-visualization", "uiux:doubao-rta-visualization"],
        ["uiux:slides", "uiux:doubao-ui-design"],
    ),
    _cat(
        "writing_docs", "文档/文案/写作",
        ["写文档", "写一份文档", "写readme", "写README", "说明文档", "技术文档", "使用说明",
         "产品介绍", "功能介绍", "写文案", "文案", "写文章", "写一篇", "文章", "改写", "润色",
         "文档结构", "文档站", "操作手册", "教程", "写作", "说明书", "写一份介绍", "介绍文档",
         "编写文档", "文档写作", "readme", "release notes", "更新日志", "changelog", "邮件",
         "周报", "报告", "策划案", "写说明", "说明文案", "去ai味", "ai味", "像人写", "太模板",
         "不要模板", "文案自然", "人感", "宣传文案", "介绍文案", "产品文档", "使用文档", "接口文档",
         "api文档", "设计文档", "技术方案文档", "写接口文档", "编写接口文档", "写产品文档"],
        ["matt:writing-shape", "potato:technical-writing", "potato:unslop", "addy:documentation-and-adrs",
         "matt:perfect-docs"],
        ["matt:writing-beats", "matt:writing-fragments", "matt:writing-for-agents"],
    ),
    _cat(
        "explain", "原理解释/代码讲解/教学",
        ["怎么运作", "如何运作", "怎么工作", "如何工作", "怎么实现", "如何实现", "实现原理", "工作原理",
         "代码讲解", "讲解一下", "解释一下", "讲讲", "原理", "教会我", "教我", "带我学", "讲明白",
         "是什么意思", "什么意思", "what is", "how does", "为什么", "为何", "调用链", "梳理逻辑",
         "技术原理", "科普", "代码走查", "讲解代码", "解释代码", "介绍一下原理", "怎么运行"],
        ["potato:how", "potato:teach", "potato:why", "matt:teach"],
        ["potato:bro", "matt:wait-what", "potato:technical-writing"],
        regexes=[(r"(如何|怎么).{0,6}(运作|工作|实现|运行)", "如何运作/实现原理解释")],
    ),
    _cat(
        "research", "调研/查资料/研究",
        ["调研", "查资料", "研究一下", "帮我研究", "文献", "一手资料", "research", "调查报告",
         "竞品分析", "市场调研", "资料收集", "查一下资料", "对比调研", "做调研", "深入调查",
         "找资料", "查一下资料", "research this"],
        ["matt:research", "addy:source-driven-development"],
        ["addy:documentation-and-adrs"],
    ),
    _cat(
        "security", "安全/漏洞/加固",
        ["安全漏洞", "安全审计", "安全加固", "安全基线", "漏洞", "加固", "注入", "xss", "csrf",
         "越权", "权限漏洞", "安全风险", "encryption", "加密", "密钥", "security", "vulnerability",
         "权限控制", "合规", "安全检查", "漏洞修复"],
        ["addy:security-and-hardening"],
        ["potato:interrogate", "addy:code-review-and-quality"],
    ),
    _cat(
        "performance", "性能优化/卡顿/基准测试",
        ["性能优化", "性能调优", "性能瓶颈", "性能测试", "优化性能", "降低延迟", "太慢", "很慢",
         "卡顿", "内存泄漏", "内存占用", "占用高", "压测", "基准测试", "benchmark", "首屏加载",
         "首屏性能", "lcp", "启动速度", "加载慢", "渲染慢", "fps低", "慢死了", "优化速度", "性能",
         "变慢", "耗时", "延迟高", "cpu占用", "内存飙升", "优化内存"],
        ["addy:performance-optimization", "potato:benchmark-checklist", "uiux:debug-optimize-lcp"],
        ["addy:observability-and-instrumentation", "potato:explain-the-number"],
    ),
    _cat(
        "release_ops", "发布/打包/部署/CI/Git",
        ["打包", "重新打包", "构建", "build", "发布", "上线", "部署", "ci/cd", "持续集成", "持续部署",
         "github actions", "流水线", "git工作流", "git 工作流", "分支策略", "版本管理", "commit规范",
         "提交代码", "git提交", "git 提交", "提pr", "开pr", "写pr", "pr描述", "pull request",
         "合并请求", "发版", "release", "deploy", "上线检查", "上线清单", "发布检查", "发布流程",
         "开源准备", "做开源准备", "开源", "版本发布", "打tag", "发布到github", "打包成exe",
         "重新构建", "构建部署", "自动化部署"],
        ["addy:shipping-and-launch", "addy:ci-cd-and-automation", "addy:git-workflow-and-versioning",
         "matt:pr", "ponytail:ponytail-task-to-pr"],
        ["superpowers:finishing-a-development-branch", "superpowers:using-git-worktrees"],
    ),
    _cat(
        "presentation", "HTML 演示文稿/幻灯片",
        ["html幻灯片", "html 幻灯片", "网页幻灯片", "chart.js幻灯片", "html演示文稿", "html 演示文稿",
         "网页演示文稿", "幻灯片设计", "演示文稿设计", "slide设计", "slides", "做一个幻灯片",
         "html slides", "网页 ppt"],
        ["uiux:slides"],
        ["uiux:doubao-ui-design", "uiux:doubao-visual-creative"],
    ),
    _cat(
        "session_ops", "会话交接/复盘/进度",
        ["交接文档", "交给另一个agent", "交接给", "handoff", "转交", "复盘", "复盘会", "总结这次",
         "会话复盘", "retro", "回顾这次", "同步进度", "我错过了什么", "刚才发生了什么", "帮我跟上",
         "更新进展", "ketchup", "回忆", "之前聊过", "之前做过", "翻聊天记录", "recall",
         "后台agent接手", "执行助理", "记住上下文", "executive assistant"],
        ["matt:handoff", "matt:retro", "potato:ketchup", "potato:recall", "matt:claude-handoff", "matt:ea"],
        [],
    ),
    _cat(
        "skill_authoring", "技能编写/Agent 规则",
        ["写skill", "写一个skill", "创建skill", "修改skill", "更新skill", "skill.md", "技能文档",
         "技能编写", "agents.md", "claude.md", "agent规则", "agent文档", "写技能", "改技能",
         "提示词规范", "harness skill", "创建技能", "新增技能", "修改技能", "更新技能"],
        ["superpowers:writing-skills", "matt:writing-for-agents", "potato:reflect", "potato:correct"],
        ["matt:writing-for-agents"],
        regexes=[(r"(写|创建|修改|更新|新增).{0,6}(skill|技能)", "编写/修改技能")],
    ),
    _cat(
        "skill_selection", "技能选择/该用哪个 Skill",
        ["用哪个技能", "用什么技能", "选哪个skill", "选哪个技能", "哪个技能合适", "用什么skill",
         "该用哪个技能", "技能选择", "skill推荐", "怎么选技能", "哪个skill适配", "用哪一个skill",
         "哪个技能可以", "适配哪个skill", "用哪个skill"],
        ["matt:ask-matt", "addy:using-agent-skills"],
        ["matt:ask-matt"],
    ),
    _cat(
        "video_editing", "视频剪辑/后期/字幕配音",
        ["视频剪辑", "剪视频", "剪一个视频", "剪成", "剪辑视频", "编辑视频", "视频后期", "精剪", "粗剪",
         "加字幕", "烧录字幕", "字幕文件", "srt", "vtt", "配音", "旁白", "口播", "混音", "背景音乐",
         "竖屏", "9:16", "短视频", "tiktok", "reels", "youtube shorts", "视频压缩", "压缩视频",
         "视频转码", "视频拼接", "合并视频", "裁剪视频", "拼接视频", "提取音频", "视频调色", "调色",
         "视频封面", "缩略图", "录屏", "屏幕录制", "演示视频", "成片", "导出视频", "视频导出",
         "片头", "片尾", "转场", "vlog", "剪掉", "去掉空白", "视频编辑", "ffmpeg", "视频格式",
         "视频自检", "视频质检", "成片检查", "视频导出", "封面图", "视频封面", "视频缩略图"],
        ["video:ffmpeg-skill", "video:ffmpeg-essentials", "video:video-editing-router", "video:captions-subtitles",
         "video:audio-mixing", "video:vertical-shorts", "video:platform-export", "video:video-qa",
         "video:voiceover-tts", "video:thumbnails", "video:screen-recording-demos", "video:motion-design-craft",
         "video:desktop-video-editing", "video:video-footage-sourcing"],
        ["video:video-planning", "video:remotion-programmatic-video", "video:moviepy-python-video",
         "video:hyperframes-html-video", "video:video-editing-router"],
        note="视频剪辑/后期专项技能",
        regexes=[(r"(剪|剪辑|裁剪|拼接|压缩|转码|导出|处理).{0,8}(视频|成片|mp4)", "剪辑/处理视频"),
                 (r"(视频|成片|vlog).{0,6}(封面|缩略图)", "视频封面/缩略图")],
    ),
    _cat(
        "video_production", "视频制作/宣传片/程序化视频",
        ["宣传片", "宣传视频", "视频制作", "做视频", "制作视频", "视频生成", "生成视频", "成片", "mp4",
         "remotion", "ae特效", "预告片", "片头", "片尾", "短视频", "分镜", "镜头脚本", "分镜头",
         "宣传视频", "动画视频", "视频成片", "动画短片", "mg动画", "科普动画", "数学动画", "原理解释视频",
         "产品视频", "广告视频", "ugc视频", "音乐视频", "mv", "视频脚本", "视频策划", "编程做视频",
         "代码做视频", "hyperframes", "moviepy", "manim", "threejs视频", "motion canvas", "视频制作需求"],
        ["video:video-editing-router", "video:video-planning", "video:ffmpeg-skill",
         "video:remotion-programmatic-video", "video:motion-design-craft", "video:hyperframes-html-video",
         "video:moviepy-python-video", "video:manim-technical-animation", "video:threejs-video-scenes",
         "video:motion-canvas-video", "video:ffmpeg-essentials", "video:captions-subtitles",
         "video:audio-mixing", "video:platform-export", "video:video-qa", "video:vertical-shorts",
         "video:thumbnails", "video:video-footage-sourcing", "video:comfyui-ai-video",
         "video:blender-video-production", "video:audiocraft-audio-generation", "video:demucs-stem-separation",
         "video:tonejs-programmatic-audio", "video:rembg-background-cutouts"],
        ["video:ffmpeg-skill", "video:remotion-programmatic-video"],
        note="视频制作/宣传片专项技能",
    ),
    _cat(
        "data_metrics", "指标分析/漏斗/实验/用户分析",
        ["指标下降", "指标下跌", "指标异动", "指标波动", "指标拆解", "转化率", "漏斗", "转化漏斗",
         "留存分析", "留存率", "用户留存", "同期群", "流失率", "用户流失", "a/b test", "a/b测试", "ab测试",
         "ab实验", "a/b实验", "实验分析", "实验设计", "随机对照", "样本量", "mde", "显著性", "置信区间",
         "p值", "用户分群", "用户分层", "客户分群", "分群分析", "rfm", "时间序列", "趋势分析", "季节性",
         "指标口径", "数据对不上", "指标对账", "mrr", "arr", "gmv", "dau", "mau", "ltv", "cac",
         "环比", "同比", "归因分析", "增长分析", "渠道分析", "周报数据", "月报数据", "kpi", "北极星指标",
         "续费率", "复购率", "客单价", "业务指标", "指标计算", "指标异动分析"],
        ["data:metric-movement-explainer", "data:funnel-analysis", "data:cohort-analysis", "data:ab-test-analysis",
         "data:experiment-design", "data:business-metrics-calculator", "data:segmentation-analysis",
         "data:time-series-analysis", "data:metric-reconciliation", "data:recurring-report",
         "data:dashboard-specification"],
        ["data:statistical-analysis", "data:programmatic-eda", "data:data-storytelling"],
        note="指标/漏斗/实验分析专项技能",
        regexes=[(r"(为什么|为啥|原因).{0,14}(转化|留存|指标|销量|收入|增长|下降|下跌|下滑|涨|跌|波动|异常)", "指标异动原因"),
                 (r"(转化率|留存率|指标|销量|收入|gmv|dau|mau|mrr|arr|客单价).{0,14}(下降|下跌|下滑|上涨|增长|跌|涨|波动|异常|为什么|为啥|原因)", "指标变化分析"),
                 (r"(数据|指标|kpi).{0,4}(周报|月报|日报|报表)", "数据周报/月报")],
    ),
    _cat(
        "data_analysis", "数据分析/表格处理/数据质量",
        ["数据分析", "数据表", "数据表格", "表格数据", "excel", "csv", "tsv", "xlsx", "数据集", "数据清洗",
         "数据处理", "数据统计", "做数据统计", "汇总数据", "数据汇总", "透视表", "缺失值", "异常值",
         "数据分布", "数据质量", "描述性统计", "探索性分析", "eda", "sql", "sql查询", "sql审查",
         "数据口径", "数据核对", "财务数据", "销售数据", "订单数据", "用户数据", "业务数据", "数据表分析",
         "分析数据", "这组数据", "表格分析", "统计一下", "数据整理", "数据探索"],
        ["data:programmatic-eda", "data:exploratory-data-analysis", "data:data-quality-audit", "data:sql-review",
         "data:business-metrics-calculator", "data:visualization-builder", "data:scientific-visualization",
         "data:statistical-analysis", "data:metric-reconciliation", "data:time-series-analysis",
         "data:segmentation-analysis", "data:dashboard-specification", "data:data-storytelling",
         "data:analysis-qa", "data:analysis-planning"],
        ["data:metric-movement-explainer", "data:funnel-analysis", "data:cohort-analysis", "data:ab-test-analysis"],
        note="数据分析/表格处理专项技能",
        regexes=[(r"(分析|统计|处理|清洗|汇总|探索).{0,12}(数据|表格|csv|excel|xlsx)", "分析/处理数据或表格"),
                 (r"(这份数据|这组数据|csv|excel|xlsx|表格|数据集).{0,12}(分析|统计|汇总|清洗|处理|探索)", "表格/数据集分析")],
    ),
    _cat(
        "script_automation", "脚本/自动化工具",
        ["写脚本", "写一个脚本", "写个脚本", "自动化脚本", "自动化工具", "批处理", "定时任务", "爬虫",
         "备份文件", "命令行工具", "cli工具", "小工具", "脚本工具", "批量处理", "批量重命名",
         "自动备份", "自动整理文件", "自动化流程"],
        ["matt:implement", "addy:incremental-implementation", "potato:figure-it-out"],
        ["matt:tdd", "potato:principle-build-the-lever"],
        regexes=[(r"(写|做|开发|实现).{0,10}(脚本|cli|命令行工具|小工具)", "编写脚本/小工具")],
    ),
]

CATEGORY_BY_ID = {c["id"]: c for c in CATEGORIES}

# 流程协议词/泛词：它们不是任务类型，不参与 skill 提示词匹配
META_HINT_TEXTS = {
    "自审", "全面自审", "复述", "重述", "用自己的话", "你自己的话", "确认目标", "理解目标",
    "我的目标", "in your own words", "自述过程", "自述每一步", "展示过程", "展示每一步",
    "每一步操作", "过程记录", "决策记录", "证明给我看", "自证", "详细过程", "复述要求",
}

# 仅当用户明确点名时才允许自动应用的“风格/总入口”类技能
NEVER_AUTO_PICK = {"potato:poteto-mode"}

SKILL_ROUTING_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "your", "you", "use", "when",
    "are", "not", "into", "then", "they", "them", "has", "have", "will", "can", "but",
    "what", "how", "why", "about", "over", "than", "only", "also", "its", "their",
    "one", "all", "any", "our", "out", "should", "would", "could", "there", "here",
}

_SKILL_NAME_HINT = re.compile(r"^\s*(?:使用|用|采用|应用|调用|按|依照|通过)\s*[“\"'`「]?", re.I)


def _is_ascii(text: str) -> bool:
    return all(ord(ch) < 128 for ch in text)


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _pattern_hit(text: str, pattern: str, compact: str | None = None) -> bool:
    p = pattern.strip().lower()
    if not p:
        return False
    if _is_ascii(p):
        # 英文短词用边界，避免 "ui" 命中 "build"、"pr" 命中 "print"
        if re.fullmatch(r"[a-z0-9][a-z0-9 ._+/-]*", p):
            body = re.escape(p).replace(r"\ ", r"\s+")
            return re.search(rf"(?<![a-z0-9_]){body}(?![a-z0-9_])", text, re.I) is not None
        return p in text
    c = compact if compact is not None else _compact(text)
    return p in text or _compact(p) in c


def _hint_hit(text: str, hint: str, compact: str | None = None) -> bool:
    h = str(hint or "").strip().lower()
    if not h or h in META_HINT_TEXTS:
        return False
    if not _is_ascii(h):
        c = compact if compact is not None else _compact(text)
        return h in text or _compact(h) in c
    if len(h) <= 4 and h.isalnum():
        return re.search(rf"(?<![a-z0-9]){re.escape(h)}(?![a-z0-9])", text) is not None
    return h in text


def _regex_search(text: str, compact: str, rx: str):
    # 含中文的正则统一在去空白文本上跑，避免“去 AI 味 / UI 原型”这类空格写法漏匹配
    target = compact if not _is_ascii(rx) else text
    return re.search(rx, target, re.I)


def _dedupe_hits(hits: list[str]) -> list[str]:
    """同一类别里被更长命中词包含的短词不重复计分。"""
    out: list[str] = []
    for h in sorted(dict.fromkeys(hits), key=len, reverse=True):
        if any(h != o and h in o for o in out):
            continue
        out.append(h)
    return sorted(out, key=lambda s: (-len(s), s))


def _weight(term: str) -> float:
    return 2.4 + min(4.2, len(term) / 2.6)


def _problem_summary(content: str, max_len: int = 48) -> str:
    text = re.sub(r"\s+", " ", str(content or "")).strip()
    if not text:
        return ""
    # 去掉纯流程句，保留真正任务诉求
    clauses = [c.strip(" ，,。；;：:！!？?") for c in re.split(r"[。；;\n]+", text) if c.strip()]
    meta_only = ("复述", "自审", "自述", "过程", "验证", "确认理解", "收到")
    useful = []
    for c in clauses:
        low = c.lower()
        if len(low) <= 8 and any(k in low for k in meta_only):
            continue
        useful.append(c)
    base = "；".join(useful[:2]) if useful else text
    return base[:max_len]


def classify_problem(content: str) -> dict:
    """第 1 步：判断问题属于哪一类、具体问题是什么、命中了什么依据。"""
    raw = str(content or "").strip()
    text = raw.lower()
    compact = _compact(text)
    if not text:
        return {
            "category": "", "category_label": "未分类", "problem": "", "confidence": "none",
            "terms": [], "ranked": [], "scores": {},
        }

    ranked: list[dict] = []
    # VURKIS 专属规则：排除视频制作场景，其余 VURKIS 界面/功能请求优先归入 VURKIS 验收类
    video_hit = any(
        _pattern_hit(text, p, compact)
        for vid in ("video_production", "video_editing")
        for p in CATEGORY_BY_ID[vid]["patterns"]
    ) or bool(re.search(r"(剪|剪辑|制作|生成|拍|做).{0,6}(视频|宣传片|短片|成片)", text))
    if "vurkis" in text and not video_hit:
        ordered: list[tuple[float, int, dict]] = []
        for order, cat in enumerate(CATEGORIES):
            score = 0.0
            hits: list[str] = []
            for pat in cat["patterns"]:
                if _pattern_hit(text, pat, compact):
                    hits.append(pat)
            hits = _dedupe_hits(hits)
            for h in hits:
                score += _weight(h)
            for rx, label in cat["regexes"]:
                m = _regex_search(text, compact, rx)
                if m:
                    matched = m.group(0).strip()
                    score += 2.5 + min(3.5, len(matched) / 5.0)
                    if matched and matched not in hits:
                        hits.append(matched)
            if score > 0:
                ordered.append((score, order, {
                    "id": cat["id"], "label": cat["label"], "score": round(score, 2),
                    "hits": hits, "primary": cat["primary"], "secondary": cat["secondary"],
                    "tertiary": cat["tertiary"], "note": cat["note"],
                }))
        # 插入 VURKIS 专项，但若同时存在更强的明确任务（如修复 bug）则让常规分类仍可竞争
        v_score = 8.0
        for h in ("界面", "ui", "改动", "改一下", "自审", "验收", "hud", "icc", "内存整理", "远程控制", "窗口", "卡片"):
            if h in compact:
                v_score += 1.2
        ordered.append((v_score, -1, {
            "id": "vurkis_ui", "label": "VURKIS 界面改动/验收",
            "score": round(v_score, 2), "hits": ["vurkis"],
            "primary": ["uiux:vurkis-change-audit"], "secondary": [], "tertiary": [],
            "note": "",
        }))
        ordered.sort(key=lambda t: (-t[0], t[1]))
    else:
        ordered = []
        for order, cat in enumerate(CATEGORIES):
            score = 0.0
            hits: list[str] = []
            for pat in cat["patterns"]:
                if _pattern_hit(text, pat, compact):
                    hits.append(pat)
            hits = _dedupe_hits(hits)
            for h in hits:
                score += _weight(h)
            for rx, label in cat["regexes"]:
                m = _regex_search(text, compact, rx)
                if m:
                    matched = m.group(0).strip()
                    score += 2.5 + min(3.5, len(matched) / 5.0)
                    if matched and matched not in hits:
                        hits.append(matched)
            if score > 0:
                ordered.append((score, order, {
                    "id": cat["id"], "label": cat["label"], "score": round(score, 2),
                    "hits": hits, "primary": cat["primary"], "secondary": cat["secondary"],
                    "tertiary": cat["tertiary"], "note": cat["note"],
                }))
        ordered.sort(key=lambda t: (-t[0], t[1]))

    ranked = [row[2] for row in ordered]
    top = ranked[0] if ranked else None
    if top and top["score"] >= 6.0:
        conf = "high"
    elif top and top["score"] >= 3.0:
        conf = "medium"
    elif top:
        conf = "low"
    else:
        conf = "none"
    terms_all: list[str] = []
    for row in ranked[:1]:
        for h in row["hits"]:
            if h not in terms_all:
                terms_all.append(h)
    if len(terms_all) < 2 and len(ranked) > 1:
        for h in ranked[1]["hits"]:
            if h not in terms_all:
                terms_all.append(h)
    return {
        "category": top["id"] if top else "",
        "category_label": top["label"] if top else "未分类",
        "problem": _problem_summary(raw),
        "confidence": conf,
        "terms": terms_all[:8],
        "ranked": ranked,
        "scores": {r["id"]: r["score"] for r in ranked},
    }


def _explicit_match(text: str, sk: dict, unique_names: set[str]) -> bool:
    group = str(sk.get("group") or "").lower()
    folder = str(sk.get("folder") or "").lower()
    name = str(sk.get("name") or "").lower()
    key = f"{group}:{folder}"
    if key and key in text:
        return True
    if folder and re.search(rf"(?:/|@){re.escape(folder)}(?![a-z0-9_-])", text):
        return True
    if name and re.search(rf"(?:/|@){re.escape(name)}(?![a-z0-9_-])", text):
        return True
    # 只对独特、足够有辨识度的技能名或“用 X 技能”句式认作显式点名
    named = name if name in unique_names else ""
    if not named and folder in unique_names and folder == name:
        named = folder
    if named:
        if len(named) >= 8 and not re.fullmatch(r"(?:using|getting|writing|running|debugging|improving|reviewing|fixing)[a-z-]*", named):
            if re.search(rf"(?<![a-z0-9_-]){re.escape(named)}(?![a-z0-9_-])", text):
                return True
        if re.search(rf"(?:使用|用|采用|应用|调用|按|依照|通过)\s*[“\"'`「]?{re.escape(named)}(?![a-z0-9_-])", text):
            return True
        if re.search(rf"(?<![a-z0-9_-]){re.escape(named)}\s*(?:技能|skill)", text):
            return True
    return False


def score_skill_candidates(content: str, skills: list[dict], hints: dict | None = None) -> list[dict]:
    """第 2 步：对全部技能做类别先验 + 直接证据打分，返回降序候选。"""
    raw = str(content or "").strip()
    text = raw.lower()
    compact = _compact(text)
    hints = hints if isinstance(hints, dict) else {}
    analysis = classify_problem(raw)

    # 类别先验：同类技能先按“属于这一类”给基础分，类内顺序只做小幅优先级，具体命中词再拉开差距
    priors: dict[str, float] = {}
    prior_labels: dict[str, list[str]] = {}
    ranked = analysis.get("ranked") or []
    if ranked:
        top_score = max(0.1, ranked[0]["score"])
        for idx, row in enumerate(ranked[:3]):
            factor = (1.0, 0.65, 0.42)[idx]
            if idx > 0:
                factor = min(factor, max(0.25, row["score"] / top_score))
            for pos, sid in enumerate(row.get("primary") or []):
                val = max(6.5, 11.5 - pos * 1.0) * factor
                if val > priors.get(sid, 0.0):
                    priors[sid] = val
                prior_labels.setdefault(sid, [])
                if row["label"] not in prior_labels[sid]:
                    prior_labels[sid].append(row["label"])
            for sid in row.get("secondary") or []:
                val = 5.0 * factor
                if val > priors.get(sid, 0.0):
                    priors[sid] = val
                prior_labels.setdefault(sid, [])
                if row["label"] not in prior_labels[sid]:
                    prior_labels[sid].append(row["label"])
            for sid in row.get("tertiary") or []:
                val = 3.0 * factor
                if val > priors.get(sid, 0.0):
                    priors[sid] = val
                prior_labels.setdefault(sid, [])
                if row["label"] not in prior_labels[sid]:
                    prior_labels[sid].append(row["label"])
    top_primary_ids = set((ranked[0].get("primary") or []) if ranked else [])

    names_count: dict[str, int] = {}
    for sk in skills:
        nm = str(sk.get("name") or "").lower()
        if nm:
            names_count[nm] = names_count.get(nm, 0) + 1
    unique_names = {nm for nm, cnt in names_count.items() if cnt == 1}

    tokens = {
        t for t in re.findall(r"[a-z][a-z0-9-]{2,}", text)
        if t not in SKILL_ROUTING_STOPWORDS
    }
    scored: list[dict] = []
    for order, sk in enumerate(skills):
        key = f"{sk.get('group', '').lower()}:{sk.get('folder', '').lower()}"
        name = str(sk.get("name") or "").lower()
        score = 0.0
        why: list[str] = []
        terms: list[str] = []
        explicit = _explicit_match(text, sk, unique_names)
        if explicit:
            score += 100.0
            why.append(f"点名 {sk.get('name') or key}")
            terms.append(str(sk.get("name") or key))
        elif key in NEVER_AUTO_PICK:
            # poteto-mode 是风格总入口，不是任务类型；未点名绝不自动套用
            scored.append({
                "score": 0.0, "skill": sk, "why": [], "explicit": False, "order": order,
                "terms": [], "category_prior": 0.0, "direct_hits": 0,
            })
            continue

        prior = priors.get(key, 0.0)
        if prior > 0 and not explicit:
            score += prior
            labels = prior_labels.get(key) or []
            if labels:
                why.append("类别 " + labels[0])

        matched_hints: list[str] = []
        direct_score = 0.0
        for kw in (hints.get(key) or []):
            k = str(kw).strip().lower()
            if not k or k in META_HINT_TEXTS:
                continue
            if _hint_hit(text, k, compact):
                matched_hints.append(str(kw))
                direct_score += 4.0 + min(4.0, len(k) / 2.5)
                terms.append(str(kw))
        if matched_hints:
            direct_score += min(3.0, max(0.0, len(matched_hints) - 1) * 1.2)
            direct_score = min(direct_score, 16.0)
            score += direct_score
            why.append("命中 " + "、".join(matched_hints[:4]))

        desc_tokens = {
            t for t in re.findall(r"[a-z][a-z0-9-]{2,}", f"{sk.get('name', '')} {sk.get('desc', '')}".lower())
            if t not in SKILL_ROUTING_STOPWORDS
        }
        common = tokens & desc_tokens
        if common:
            score += min(3.0, 0.8 * len(common))
            why.append("词义 " + " ".join(sorted(common)[:3]))
            terms.extend(sorted(common)[:3])

        # 同名 tdd 技能：开发测试类优先 Matt
        if str(sk.get("folder") or "").lower() == "tdd" and sk.get("group") == "matt" and matched_hints:
            score += 1.0

        scored.append({
            "score": round(score, 2), "skill": sk, "why": why, "explicit": explicit, "order": order,
            "terms": list(dict.fromkeys(terms)), "category_prior": round(prior, 2),
            "direct_hits": len(matched_hints), "in_top_primary": key in top_primary_ids,
            "analysis": analysis,
        })

    scored.sort(key=lambda r: (-r["score"], r["order"]))
    return scored


def pick_skill(content: str, skills: list[dict], hints: dict | None = None) -> dict:
    """第 3 步：选适配技能；证据不足或没有合适专项技能时返回 skill=None，不再硬套兜底。"""
    raw = str(content or "").strip()
    if not skills:
        return {
            "skill": None, "score": 0.0, "confidence": "none", "reason": "内置技能清单为空",
            "fallback": False, "explicit": False, "category": "", "category_label": "未分类",
            "problem": _problem_summary(raw), "terms": [], "candidates": [],
        }
    scored = score_skill_candidates(raw, skills, hints)
    analysis = classify_problem(raw)
    top = scored[0] if scored else None
    second = scored[1] if len(scored) > 1 else None
    top_score = float(top["score"]) if top else 0.0
    second_score = float(second["score"]) if second else 0.0
    margin = top_score - second_score
    cat_label = analysis.get("category_label") or "未分类"
    cat_terms = list(analysis.get("terms") or [])
    problem = analysis.get("problem") or ""

    def _packed(skill, score, conf, reason, explicit=False, terms=None, fallback=False) -> dict:
        return {
            "skill": skill, "score": round(float(score), 2), "confidence": conf,
            "reason": str(reason)[:72], "fallback": fallback, "explicit": bool(explicit),
            "category": analysis.get("category", ""), "category_label": cat_label,
            "problem": problem, "terms": list(dict.fromkeys(terms or [])),
            "candidates": [
                {"skill_id": r["skill"].get("id", ""), "score": r["score"],
                 "why": r.get("why", [])[:3]}
                for r in scored[:5] if r.get("skill")
            ],
        }

    if top is None or not top.get("skill"):
        return _packed(None, 0.0, "none", f"{cat_label}：未识别到可匹配的技能")

    # 显式点名：只要技能在清单里就直接采用
    if top.get("explicit"):
        return _packed(top["skill"], top_score, "high", f"点名技能 {top['skill'].get('name')}",
                       explicit=True, terms=top.get("terms"))

    # 证据门槛：必须具备类别先验或直接命中，且与第二名拉开差距
    cat_supported = top.get("category_prior", 0.0) > 0 or top.get("direct_hits", 0) > 0
    evidence_terms = [t for t in (cat_terms + list(top.get("terms") or [])) if t]
    if not cat_supported:
        return _packed(None, top_score, "none",
                       f"{cat_label}：未找到足够适配的专项技能" + (f"（命中 {'、'.join(cat_terms[:3])}）" if cat_terms else ""),
                       terms=evidence_terms)
    if top_score < 8.0:
        return _packed(None, top_score, "low",
                       f"{cat_label}：匹配证据不足，不硬套技能" + (f"（命中 {'、'.join(cat_terms[:3])}）" if cat_terms else ""),
                       terms=evidence_terms)
    if top_score < 10.5 and margin < 1.0 and not top.get("in_top_primary"):
        return _packed(None, top_score, "low",
                       f"{cat_label}：候选技能区分度不足，不硬套技能",
                       terms=evidence_terms)

    in_primary = bool(top.get("in_top_primary") or top.get("category_prior", 0.0) >= 10.0)
    if top_score >= 15.0 and margin >= 2.5:
        conf = "high"
    elif in_primary and top_score >= 11.0 and margin >= 1.8:
        conf = "high"
    elif top_score >= 11.0 and margin >= 1.8 and (in_primary or top.get("direct_hits", 0) >= 1):
        conf = "medium"
    else:
        conf = "medium"

    # 理由写成用户能看懂的分类 + 依据
    ev = []
    for t in cat_terms:
        if t not in ev:
            ev.append(t)
    for t in (top.get("terms") or []):
        if t not in ev and len(ev) < 4:
            ev.append(str(t))
    reason = f"{cat_label}：命中 {'、'.join(ev[:3])}" if ev else f"{cat_label}：匹配 {top['skill'].get('name', '')}"
    return _packed(top["skill"], top_score, conf, reason, terms=ev)


def route_meta(content: str, skills: list[dict], hints: dict | None = None) -> dict:
    """供外部诊断/测试使用：返回完整分类与候选信息。"""
    analysis = classify_problem(content)
    picked = pick_skill(content, skills, hints)
    picked["analysis"] = analysis
    return picked
