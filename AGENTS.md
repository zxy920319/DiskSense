<!-- witchup:start -->
## Witchup 协作

在本仓库的 `.witchup/project.yaml` 核对项目。运行 `witchup projects` 查看本机已授权项目，用 `witchup --project <UUID> status` 核对身份、权限和有效期。项目不明确时先确认，不能沿用其他项目的授权。

向 `witchup --project <UUID> overview` 和 `witchup --project <UUID> history` 的标准输入传入 `{}`，核对当前发布的指令和任务范围。跨项目协作前，先核对接口所属项目的权威文档和访问权限。使用 Memory 前先运行 `witchup --project <UUID> memory status`。无法访问时说明验证缺口，不推断批准或发布状态。
<!-- witchup:end -->
