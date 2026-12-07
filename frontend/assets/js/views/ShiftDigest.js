(function () {
  window.ShiftDigest = {
    data() {
      return { board: null, cuts: [], err: "" };
    },
    methods: {
      async load() {
        try {
          const [b, p] = await Promise.all([YarnApi.shiftBoard(), YarnApi.pendingCuts()]);
          this.board = b;
          this.cuts = p.items || [];
        } catch (e) {
          this.err = e.message;
        }
      },
    },
    mounted() {
      this.load();
    },
    template:
      '<div class="panel">' +
      '<div class="panel-head">班次摘要与裁切口</div>' +
      '<p class="err" v-if="err" style="padding:0 16px">{{ err }}</p>' +
      '<div class="detail-grid" v-if="board">' +
      '<div><h3>在制概况</h3>' +
      '<div class="kv" v-for="(cnt, st) in board.digest.by_status" :key="st">' +
      '<span class="k">{{ st }}</span><span>{{ cnt }} 批</span></div>' +
      '<p>含水偏高 {{ board.digest.moist_high }} 批 · 色牢待回 {{ board.digest.colorfast_wait }} 批</p>' +
      '<h3>染缸占用</h3>' +
      '<ul style="font-size:0.85rem;padding-left:18px">' +
      '<li v-for="v in board.vats" :key="v.vat_code">' +
      '{{ v.vat_code }}：' +
      '<span v-if="v.occupied">{{ v.lot_code }}（{{ v.color_name }}）</span>' +
      '<span v-else style="color:var(--muted)">空闲</span>' +
      '<span v-if="v.shadow_pending" class="badge badge-warn" style="margin-left:6px">影子笺待核</span>' +
      '</li></ul></div>' +
      '<div><h3>待实现裁切（{{ cuts.length }}）</h3>' +
      '<ul style="font-size:0.85rem;max-height:360px;overflow:auto;padding-left:18px">' +
      '<li v-for="c in cuts" :key="c.id">{{ c.label }}</li></ul></div></div></div>',
  };
})();