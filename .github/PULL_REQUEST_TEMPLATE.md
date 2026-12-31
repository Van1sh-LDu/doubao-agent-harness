## 改动内容

<!-- 简要说明解决什么问题、改了哪些文件或行为。 -->

## 验证

- [ ] `python scripts/pre_release_check.py`
- [ ] `python -m unittest discover -s tests -v`
- [ ] 涉及界面时已在本机启动侧边窗检查布局与交互
- [ ] 涉及打包配置时已运行 `build.ps1` 验证两个 exe
- [ ] 涉及安装包配置时已运行 `scripts/build_installer.ps1` 验证安装包

## 自审

- [ ] 未在任务运行中引入豆包主界面操作或 UI Steer
- [ ] 未提交 API Key、个人路径、真实队列、会话内容或未脱敏截图
- [ ] 路由规则/技能改动有回归用例，未误伤流程协议词
- [ ] 新增或修改第三方技能已核对许可证并更新 `THIRD_PARTY_NOTICES.md`
- [ ] 用户可见行为变化已更新对应文档（只写必要的一处）
