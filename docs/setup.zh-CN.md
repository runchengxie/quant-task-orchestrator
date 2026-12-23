# 批量因子任务

[English](setup.md#batch-reconciliation-for-factor-studies)


## 批量核对因子研究任务

每个已获批的提案使用一个 Research 适配器。运行
`quant-task factor-plan --config CONFIG --key study-v1 --adapter daily --adapter fusion --output PLAN`
生成包含独立步骤的计划，并固定输入摘要。后续仍需按常规流程提交、审批和运行。
命令拒绝重复提案和其他类型的适配器，不创建提案、训练任务或生产定时任务。
