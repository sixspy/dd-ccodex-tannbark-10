// tannbark-10 · 工段交接页：下工段正式账 + 停鼓转入闸看板
// 反「假绿」契约：本页不自行推断可转状态，闸色调与可转标志一律来自
// 后端策略闸 policy.evaluate_halt_gate（/api/handoffs/board 的 gate/can_transfer）。
// 停鼓牌未撤 -> gate.tone='red'、can_transfer=false，按钮不渲染/禁用；
// 只有撤牌后 gate.tone='green' 才允许办理（甲路径同事务落正式账）。
const ViewHandoff = {
  props: { canWrite: Boolean },
  emits: ["msg"],
  data() {
    return {
      board: { items: [], candidates: [] },
      form: {
        handoff_code: "",
        batch_id: null,
        to_section: "检选工段",
        qty_heads: "",
        note: "",
      },
    };
  },
  async mounted() {
    await this.reload();
  },
  methods: {
    async reload() {
      try {
        this.board = await BarkApi.handoffBoard();
      } catch (e) {
        this.$emit("msg", e.message);
      }
    },
    gateClass(gate) {
      return gate && gate.tone === "green" ? "ok" : "bad";
    },
    async createFor(c) {
      // 行内快捷交接：单号按场次生成，数量取进场头数；仍走同一甲路径写口
      const code = `XFER-${c.batch_code.replace(/[^A-Za-z0-9]/g, "")}-${Date.now().toString(36).toUpperCase()}`;
      await this.submit({
        handoff_code: code,
        batch_id: c.id,
        to_section: "检选工段",
        qty_heads: c.head_in,
        note: "交接页快捷办理",
      });
    },
    async submit(over) {
      const body = over || {
        handoff_code: this.form.handoff_code.trim(),
        batch_id: Number(this.form.batch_id),
        to_section: this.form.to_section || "检选工段",
        qty_heads: this.form.qty_heads === "" ? 0 : Number(this.form.qty_heads),
        note: this.form.note,
      };
      if (!body.handoff_code) {
        this.$emit("msg", "交接单号不能为空");
        return;
      }
      if (!body.batch_id) {
        this.$emit("msg", "请选择转鼓批次");
        return;
      }
      try {
        await BarkApi.handoffCreate(body);
        this.$emit("msg", `交接单 ${body.handoff_code} 已入下工段正式账`);
        this.form.handoff_code = "";
        this.form.batch_id = null;
        this.form.qty_heads = "";
        this.form.note = "";
        await this.reload();
      } catch (e) {
        // 400 停鼓闸拒绝 / 409 闸争用 / 重复入账，均在此原样呈现
        this.$emit("msg", e.message);
        await this.reload();
      }
    },
  },
  template: `
  <div>
    <div class="panel rule-banner rule-banner-red">
      <h3>工段交接 · 停鼓转入闸</h3>
      <p style="font-size:0.92rem;line-height:1.8;margin:6px 0">
        独核句：<strong>停鼓牌未撤，下段账只许影子待转。</strong>
        本台采甲路径：停鼓态核验与正式写入同事务，失败回滚、正式区零增行；
        下方红绿裁决由策略闸统一给出，<strong>停鼓批次一律红牌禁转，不显示可转假绿</strong>。
      </p>
    </div>

    <div class="panel">
      <h3>可交接批次（策略闸实时裁决）</h3>
      <table class="data">
        <thead>
          <tr><th>转鼓场次</th><th>槽</th><th>场次状态</th><th>停鼓牌</th>
              <th>闸裁决</th><th>可转</th><th>已入交接</th><th></th></tr>
        </thead>
        <tbody>
          <tr v-for="c in board.candidates" :key="c.id">
            <td>{{ c.batch_code }}</td>
            <td>{{ c.vat_code }}</td>
            <td>{{ c.status }}</td>
            <td>
              <span v-if="c.halt_card" class="tag bad">{{ c.halt_card.card_code }} · {{ c.halt_card.shift }}</span>
              <span v-else class="tag">无在牌</span>
            </td>
            <td>
              <span class="tag" :class="gateClass(c.gate)">{{ c.gate ? c.gate.label : '无裁决' }}</span>
            </td>
            <td>
              <span class="tag" :class="c.can_transfer ? 'ok' : 'bad'">
                {{ c.can_transfer ? '可转' : '禁转' }}
              </span>
            </td>
            <td>{{ c.existing_handoff ? c.existing_handoff.handoff_code : '—' }}</td>
            <td>
              <button class="btn" v-if="canWrite && c.can_transfer"
                      @click="createFor(c)">办理交接</button>
              <button class="btn btn-ghost" v-else-if="canWrite && c.status==='鞣制中'"
                      disabled title="停鼓牌未撤或已交接，闸不放行">禁转</button>
            </td>
          </tr>
        </tbody>
      </table>
      <button class="btn btn-ghost" style="margin-top:12px" @click="reload">刷新闸态</button>
    </div>

    <div class="panel">
      <h3>下工段正式账（section_handoffs）</h3>
      <table class="data">
        <thead>
          <tr><th>交接单号</th><th>批次</th><th>转出→转入工段</th><th>头数</th>
              <th>入账状态</th><th>闸裁决</th><th>经办人</th><th>时间</th><th>备注</th></tr>
        </thead>
        <tbody>
          <tr v-for="h in board.items" :key="h.id">
            <td>{{ h.handoff_code }}</td>
            <td>{{ h.batch_code }}</td>
            <td style="font-size:0.82rem">{{ h.from_section }} → {{ h.to_section }}</td>
            <td>{{ h.qty_heads }}</td>
            <td><span class="tag ok">{{ h.status }}</span></td>
            <td><span class="tag" :class="h.gate_tone === 'green' ? 'ok' : 'bad'">{{ h.gate_verdict }}</span></td>
            <td>{{ h.created_by }}</td>
            <td style="font-size:0.78rem">{{ h.created_at }}</td>
            <td>{{ h.note || '—' }}</td>
          </tr>
          <tr v-if="board.items.length === 0">
            <td colspan="9" style="text-align:center;color:#8a9468">
              正式账暂无交接行——停鼓未撤的转入尝试已被同事务回滚
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="panel" v-if="canWrite">
      <h3>手工办理交接（甲路径写口）</h3>
      <div class="row">
        <label>交接单号<input v-model="form.handoff_code" placeholder="如 XFER-TB10-001"/></label>
        <label>转鼓批次<select v-model="form.batch_id">
          <option :value="null">选择批次</option>
          <option v-for="c in board.candidates" :key="c.id" :value="c.id"
                  :disabled="!c.can_transfer">
            {{ c.batch_code }} · {{ c.gate ? c.gate.label : '' }}{{ c.can_transfer ? '' : '（禁转）' }}
          </option>
        </select></label>
        <label>转入工段<input v-model="form.to_section"/></label>
        <label>头数<input type="number" v-model.number="form.qty_heads" placeholder="留空取进场头数"/></label>
        <button class="btn" :disabled="!form.batch_id" @click="submit()">提交正式交接</button>
      </div>
      <div class="row">
        <label style="flex:3">备注<input v-model="form.note"/></label>
      </div>
    </div>
  </div>
  `,
};
