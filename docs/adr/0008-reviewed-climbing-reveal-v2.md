# 已复核真实攀爬段驱动 reveal v2

**状态：初稿（#43 最小闭环；#44 多遍候选与参考遍；#45 有效接触确认；#46 补点与归属复核；#47 几何分级显示；#48 合集同批与草稿证据门；#49 实片阶段与邻点改配回归）。**

全片 contacts 同时记录读线、真实攀爬、终端下降与离墙证据。旧 reveal 直接累计全片 `on`，使读线遮挡和终端下降接触进入线路图卡与接触进度牌。若只在渲染器里删牌，图卡、HUD 与后续复核仍会各说一套。

## 决策

- **阶段是正式输入，不改写全片接触**：`climbing_climb_phases_v1` 记录读线、真实攀爬、终端下降、离墙与未知区间；每段有来源、证据帧和 `agent_review`。智能体复核不是人工接触真值，也不能用于自动准确率宣称。全片 `climbing_contacts_v1` 的 on/off/unknown 与原字节保持不变。
- **阶段范围决定 reveal 的证据边界**：reveal v2 在参考遍的半开区间 `[t0,t1)` 内过滤证据，再按颜色候选与有效接触确认重算首末时刻、计数、肢体与 `order`。生成和 `check reveal` 共用同一过滤函数；v2 校验必须同时提供 holds、contacts 与 phases。无 reference 的 #43 单区间输入继续兼容。
- **#44 的 phases 命令先产候选再应用复核**：biomech、contacts 与带 cues 的真实证据帧共同生成读线、真实攀爬、终端下降、离墙和未知候选。低髋起步需要 weight_start 证据与该肢支撑，不要求双脚离垫；短间隙、连续攀爬帧或有 Dyno 证据的窗口可桥接，内部下撤/横移/降重心/无支撑本身不是终端下降。#49 实片回归进一步明确：没有观察到 off-wall/terminal 边界时，攀爬旗标间隙本身不另造一次尝试。
- **唯一参考遍决定 reveal**：复核完成后依次按有效岩点数、向上覆盖、登顶/落地证据和更早起点排序；仍相同取更早一遍。有效岩点与 reveal 自动确认共用唯一视频帧、直接 on、同肢连续run口径，bridge 与离散记录不得抬高排名。contact_reviews 绑定已选 phases 的哈希，不反向参与选遍形成循环；短复核只在参考遍确定后进入 reveal。选择记录完整排名、理由、证据帧与 approved `agent_review`，复核不得指定规则之外的赢家。其它 approved 真实段只作复核。reveal/check 镜像并核对 reference 快照。
- **证据不足按条降级**：pending、缺证据帧、缺 COM 或零合格候选不产生 reference；只有未知证据不会伪造真实攀爬区间。候选与选择固定输入路径和 SHA-256，同一输入可重放。
- **#45 使用唯一视频帧与同肢连续确认**：同一帧多肢接触同一点只计一帧；自动确认默认要求同一肢体连续四个直接 on 唯一帧。离散记录不能相加，不同肢体不能凑门。contacts 的短间隙桥接显式标为 `on/bridge`，legacy 行为不变，但桥接帧不进入 v2 证据；unknown 永不自动升级。
- **短接触先候选、复核后纳入**：每个不足门的同肢连续run成为 `contact_review_candidates` 项，即使同点另一run已自动合格也不省略，记录候选身份、帧号、首末时刻和肢体。独立 `climbing_contact_reviews_v1` 绑定 media 与 contacts/phases 哈希，记录候选内证据帧和 `agent_review`；只有自动合格与 approved run 聚合事件，pending/rejected 不贡献 `t/t_end/n_frames/limbs/order`。智能体复核与人工接触真值保持分离，不据此宣称自动准确率。
- **首触与确认完成分离**：事件 `t` 取首次接触，`confirmed_t` 取自动run达标帧或获批短候选末帧，`confirmation` 记录自动肢体或 agent candidate_id；`order` 按 `t`，不按确认完成时刻。
- **身份随产物传播**：v2 记录媒体描述、阶段快照以及 media/holds/contacts/phases 的 SHA-256；使用短接触复核时同时记录 contact_reviews 路径与哈希。事件记录 `phase_id`。任一输入变化后必须重算，旧结果不得借原路径继续消费。生成与 check 共用唯一帧、连续run、候选复核和排序口径。
- **过滤审计进入 v2 契约**：`filter_audit` 记录过滤前后逐肢 on 记录与唯一岩点帧数、按视频阶段和排除原因的数量，以及逐岩点/阶段/原因的肢体、唯一帧和首末时刻。生成与 check 从当前 contacts/phases/reviews/supplements 同源重算，旧 real summary 不可替代。
- **读线视频消费 v2 前执行同一身份与几何门**：除 schema/尺寸外，必须核对内嵌媒体与当前媒体 SHA、holds/contacts/phases 以及已声明 contact_reviews/supplements 的当前字节，复核 phases/reference 媒体身份；逐事件比较 `geometry_type/x/y/bbox`，center 另比固定半径与来源。同尺寸不同媒体、旧上游或事件几何篡改均在解码前拒绝；静帧与视频在 climbing-explain-render 内共用几何校验，不跨技能 import。
- **图卡与进度牌是同一 reveal 的两个视图**：两类清单都记录 reveal、holds、空墙帧与媒体身份，并逐事件镜像 `order/hold_id/phase_id`。`contact_order` 是 reveal 身份与合集默认显示编号；只有显式 `--label line` 才把 hold-map 的 `line_no` 当显示标签，不改 order（ADR 0007）。合集在图卡与进度牌同用时引用 `route_card.json`，三方同序同身份才可装配。
- **legacy 只能审阅**：无 `--phases` 的 v1 行为保留给旧项目与既有真实叠加路径；v1 不得生成新线路图卡、接触进度牌或合集 HUD。证据不足时该线路降级，不回退到全片 v1。
- **#46 候选不改三态**：参考遍内稳定无匹配腕踝、contour/motion/pass-through 可疑接触、支撑锁存到可疑邻点及普通匹配run都进入带逐帧证据的队列；keypoint/no-pose unknown 不升级，终端下降不产候选。
- **正式补点仍由 GRIP 完成**：#46 的初始 pixels 路径要求 approved `route=in` 新点有独立确认 center+bbox，经 `edit --add` 得到唯一可用像素轮廓和稳定 id；复核框或观测腕踝不能冒充掩码。随后重跑 contacts 与 reveal。既有 id 可经复核归属本线，approved `route=out` 只排除该候选的帧/肢/旧 id 证据；region/center 的例外以下条 #47 为准。
- **#49 实片回归闭合既有 id 的邻点改配**：approved route=in 把候选内的直接 on 证据迁到复核指定的既有 id，旧 id 的对应证据排除；unknown/bridge 不升级。若改配后仍不足连续门，短接触候选挂在**新 id** 上，必须再经 contact review，不把 supplement 的归属复核当作接触时长确认。
- **补点身份进入同批校验**：apply report 绑定 candidates/reviews/holds/phases 和原 contacts；reveal 记录 report 哈希，事件与图卡/进度牌共同镜像 contact_source、hold_source、geometry_type。合集同时核对这些字段，篡改或输入变化即失效。
- **#47 弱几何不再借整框填色冒充精度**：新点仍由 GRIP `edit --add` 取得稳定 id/色簇；pixels 需要可用像素轮廓，region 只需确认 center+bbox，center 只需确认 center+center_radius 且 bbox=null。region/center 的 holds/apply/reveal 记录实际几何，center 另记固定半径与 agent_review 来源。图卡对 region 只画虚线区域圈、对 center 只画固定点圈，不恢复整框本色；进度牌清单镜像同一 center/半径/来源，合集按 reveal 的画布缩放复核三者。事件坐标偏离 holds、缺中心/半径或几何未知均拒绝。
- **#48 同批身份一直审到安装前**：合集图卡必须引用 route_card.json，不能只带孤立 PNG；即使无进度牌也拒绝 legacy。build_plan 核对当前媒体、holds/contacts/phases、可选复核、reveal、空墙帧与 numbering，并核对图卡/进度牌的事件和画布几何。plan 的 `evidence` 保存这些非媒体输入身份，audit_draft 与安装前审计复核当前字节。单条证据不足用 routes[].degradation 显式记录并保留主片；旧证据不一致仍拒绝，不自动降级。

## 实片验收边界

- #49 已用当前合集实片补上阶段旗标间隙与既有 id 邻点改配的公开回归；合成契约与实片复核分别留痕，互不冒充。
- 实片复核不使用 GPU 重跑姿态，不把 agent review 当人工接触真值，也不据此宣称自动准确率、召回率或提升。

## 后果

- 读线持续 `on`、终端下降 `on` 以及同一岩点跨阶段的混合接触都有公开 CLI 回归；s03 的 `6.133 s` 既有契约样例，也在 #49 的当前实片 reveal 中重算得到。
- 多遍、无完攀、垫上起步、内部下撤、Dyno、终端下降与完全同分均有公开 CLI 回归；s13 在 #49 中重放第二遍选择，并将 Dyno 三帧从错误邻点改配到既有真实接触 id。
- 同帧多肢、交错肢体、离散/桥接误触、短 Dyno 复核、unknown 断run、`t/confirmed_t/order` 和篡改 check 都有公开 CLI 回归；这些是合成契约证据，不是实片准确率结果。
- 旧图卡或进度牌不能仅因 PNG 仍存在就视为有效；当前 reveal 的文件哈希、事件集合或顺序变化都会使合集校验失败。
- 读线展示事件继续只描述展示时刻，不回写首次有效接触（ADR 0006）；R/E 权限边界不变（ADR 0004）。
- hold-map 的检测、配准、建图与瓦片复核实现没有复制或修改；本闭环只消费其既有 holds/motion 公开契约。多帧无遮挡补点仍走 hold-map 自己的 review apply，不能把其旧式 reveal --t0/--t1 说明覆盖为 phases/reference v2。
