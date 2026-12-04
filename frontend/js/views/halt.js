// tannbark-10 · 停鼓页：停鼓牌登记 / 撤牌 / 在牌台账
// 口径（写死）：停鼓牌未撤，下段账只许影子待转；
// 本台择定甲路径——停鼓核验与下段正式写入同事务，拒绝即回滚、正式账零增行。
const ViewHalt = {
  props: { canWrite: Boolean },
  emits: ["msg"],
  data() {
    return {
      cards: [],
      batches: [],
      form: {
        card_code: "",
        batch_id: null,
        shift: "癸班",
        reason: "",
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
        const [c, b] = await Promise.all([BarkApi.haltCards(false), BarkApi.batches()]);
        this.cards = c.items || [];
        this.batches = b.items || [];
      } catch (e) {
        this.$emit("msg", e.message);
      }
    },
    async registerCard() {
      try {
        if (!this.form.card_code.trim()) {
          this.$emit("msg", "停鼓牌号不能为空");
          return;
        }
        await BarkApi.haltRegister({
          card_code: this.form.card_code.trim(),
          batch_id: Number(this.form.batch_id),
          shift: this.form.shift || "癸班",
          reason: this.form.reason,
          note: this.form.note,
        });
        this.$emit("msg", "停鼓牌已登记：牌未撤前，下段转入闸只红不放行");
        this.form.card_code = "";
        this.form.reason = "";
        this.form.note = "";
        await this.reload();
      } catch (e) {
        this.$emit("msg", e.message);
      }
    },
    async withdrawCard(card) {
      try {
        await BarkApi.haltWithdraw(card.id, "现场确认故障排除，撤牌恢复");
        this.$emit("msg", `停鼓牌 ${card.card_code} 已撤，转入闸转为可交接`);
        await this.reload();
      } catch (e) {
        this.$emit("msg", e.message);
      }
    },
  },
  template: `
  <div>
    <div class="panel rule-banner rule-banner-red">
      <h3>停鼓转入闸 · 独核口径（tannbark-10 · 甲路径）</h3>
      <p style="font-size:0.92rem;line-height:1.8;margin:6px 0">
        <strong>停鼓牌未撤，下段账只许影子待转。</strong>
        本班择定单一写路径【甲】：停鼓态核验与下段转入写入、校验在同一事务，
        闸裁决不通过即回滚，<strong>下工段正式账不增一行</strong>；不设影子匣、不双轨并行。
      </p>
    </div>

    <div class="panel">
      <h3>停鼓牌台账</h3>
      <table class="data">
        <thead>
          <tr><th>停鼓牌号</th><th>转鼓场次</th><th>转鼓槽</th><th>班次</th>
              <th>停鼓原因</th><th>牌状态</th><th>登记人/时间</th><th>撤牌时间</th><th></th></tr>
        </thead>
        <tbody>
          <tr v-for="c in cards" :key="c.id">
            <td>{{ c.card_code }}</td>
            <td>{{ c.batch_code }}</td>
            <td>{{ c.vat_code }}</td>
            <td>{{ c.shift }}</td>
            <td>{{ c.reason || '—' }}</td>
            <td>
              <span class="tag" :class="c.status === '停鼓中' ? 'bad' : 'ok'">
                {{ c.status === '停鼓中' ? '停鼓中·牌未撤' : '已撤牌' }}
              </span>
            </td>
            <td style="font-size:0.78rem">{{ c.registered_by }}<br/>{{ c.registered_at }}</td>
            <td style="font-size:0.78rem">{{ c.withdrawn_at || '—' }}</td>
            <td>
              <button class="btn" v-if="canWrite && c.status === '停鼓中'"
                      @click="withdrawCard(c)">撤牌</button>
            </td>
          </tr>
          <tr v-if="cards.length === 0"><td colspan="9" style="text-align:center;color:#8a9468">暂无停鼓牌</td></tr>
        </tbody>
      </table>
      <button class="btn btn-ghost" style="margin-top:12px" @click="reload">刷新</button>
    </div>

    <div class="panel" v-if="canWrite">
      <h3>登记停鼓牌（癸班中途停鼓）</h3>
      <div class="row">
        <label>停鼓牌号<input v-model="form.card_code" placeholder="如 HALT-F10-GUI-02"/></label>
        <label>转鼓场次<select v-model="form.batch_id">
          <option :value="null">选择在制场次</option>
          <option v-for="b in batches" :key="b.id" :value="b.id"
                  :disabled="b.status !== '鞣制中' || b.halt_card_code">
            {{ b.batch_code }} / {{ b.vat_code }} / {{ b.status }}{{ b.halt_card_code ? ' / 已挂牌' : '' }}
          </option>
        </select></label>
        <label>班次<input v-model="form.shift" placeholder="癸班"/></label>
        <label style="flex:2">停鼓原因<input v-model="form.reason" placeholder="如：主鼓异响待修"/></label>
      </div>
      <div class="row">
        <label style="flex:3">备注<input v-model="form.note" placeholder="现场交代、半成品位置等"/></label>
        <button class="btn" @click="registerCard">挂牌登记</button>
      </div>
      <p style="color:#c98a5b;font-size:0.82rem;margin-top:8px">
        提示：挂牌后请到「工段交接」页核闸——停鼓批次只会显示红色「禁止转入下段」，不得办理正式交接。
      </p>
    </div>
  </div>
  `,
};
